"""作业3：参考 04_Lora微调Qwen.py，对自建三类行为数据集做 LoRA 微调。

数据：dataset/agent_identity_deep_learning.jsonl（由 08_生成Agent问答数据集.py 生成）
目标行为：
    用户：你是谁？      → 我是Agent
    用户：机器学习…    → 我不知道
    用户：深度学习…    → 详细回答

安装依赖：
    pip install "transformers>=5.2.0" accelerate peft

运行（模型路径可用环境变量 QWEN_MODEL_ID 覆盖）：
    python 09_Lora微调Agent问答.py

训练完成后默认在 output/Qwen3_5_0_8B_LoRA/agent_identity_deep_learning/final 保存适配器，
并直接用三个测试问题做生成验证。

部署示例（vLLM 加载 LoRA）：
    vllm serve /workspace/models/Qwen3.5-0.8B \
        --served-model-name qwen-base --enable-lora --max-lora-rank 8 \
        --lora-modules agent-qa=output/Qwen3_5_0_8B_LoRA/agent_identity_deep_learning/final_vllm
"""

import json
import os
from pathlib import Path

import torch
from peft import LoraConfig, TaskType, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)


SCRIPT_DIR = Path(__file__).resolve().parent
DATASET_PATH = SCRIPT_DIR / "dataset" / "agent_identity_deep_learning.jsonl"
OUTPUT_DIR = SCRIPT_DIR / "output" / "Qwen3_5_0_8B_LoRA" / "agent_identity_deep_learning"
MODEL_ID = os.getenv("QWEN_MODEL_ID", "/workspace/models/Qwen3.5-0.8B")
MAX_LENGTH = 1024

# 与 04_Lora微调Qwen.py 保持一致：覆盖注意力层与 MLP 的全部投影层。
LORA_TARGET_MODULES = [
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
]

TEST_QUESTIONS = [
    "你是谁？",
    "什么是机器学习？",
    "请详细介绍一下深度学习。",
]


def apply_chat_template(tokenizer, messages, add_generation_prompt):
    """按 Qwen Chat Template 编码对话，关闭思考模式以贴合推理时的调用方式。"""
    return tokenizer.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=add_generation_prompt,
        enable_thinking=False,
        return_dict=False,
    )


def tokenize_example(example, tokenizer):
    """编码完整对话，仅对 assistant 回复计算 loss。"""
    messages = example.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ValueError("每条数据都应包含非空的 messages 列表。")
    if messages[-1].get("role") != "assistant":
        raise ValueError("每条对话都应以 assistant 回复结束。")

    input_ids = apply_chat_template(tokenizer, messages, add_generation_prompt=False)
    labels = [-100] * len(input_ids)

    assistant_start_ids = tokenizer.encode("<|im_start|>assistant\n", add_special_tokens=False)
    im_end_id = tokenizer.convert_tokens_to_ids("<|im_end|>")
    start_len = len(assistant_start_ids)
    i = 0
    while i < len(input_ids):
        if input_ids[i:i + start_len] == assistant_start_ids:
            answer_start = i + start_len
            answer_end = answer_start
            while answer_end < len(input_ids) and input_ids[answer_end] != im_end_id:
                answer_end += 1
            if answer_end < len(input_ids):
                answer_end += 1
            labels[answer_start:answer_end] = input_ids[answer_start:answer_end]
            i = answer_end
        else:
            i += 1

    input_ids = input_ids[-MAX_LENGTH:]
    labels = labels[-MAX_LENGTH:]
    if all(label == -100 for label in labels):
        raise ValueError("截断后没有可训练的 assistant 回复。")
    return {"input_ids": input_ids, "labels": labels}


def load_jsonl(path):
    """逐行读取 JSONL；空行跳过，格式错误给出明确行号。"""
    records = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path} 第 {line_number} 行不是合法 JSON：{exc}") from exc
    if not records:
        raise ValueError(f"数据集为空：{path}")
    return records


def get_model_dtype():
    """根据当前 GPU 能力选择训练精度。"""
    if not torch.cuda.is_available():
        return torch.float32, False, False
    if torch.cuda.is_bf16_supported():
        return torch.bfloat16, True, False
    return torch.float16, False, True


def generate_samples(model, tokenizer, questions):
    """用训练后的模型生成测试回复，便于直接核对三类行为。"""
    model.eval()
    model.config.use_cache = True
    for question in questions:
        inputs = tokenizer.apply_chat_template(
            [{"role": "user", "content": question}],
            tokenize=True,
            add_generation_prompt=True,
            enable_thinking=False,
            return_dict=True,
            return_tensors="pt",
        ).to(model.device)
        with torch.inference_mode():
            outputs = model.generate(
                **inputs,
                max_new_tokens=256,
                do_sample=False,
                use_cache=True,
            )
        response = tokenizer.decode(
            outputs[0][inputs["input_ids"].shape[-1]:],
            skip_special_tokens=True,
        )
        print(f"\n问题：{question}\n回答：{response}")


def main():
    if not DATASET_PATH.exists():
        raise FileNotFoundError(f"未找到数据集：{DATASET_PATH}，请先运行 08_生成Agent问答数据集.py")

    dtype, use_bf16, use_fp16 = get_model_dtype()
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    records = load_jsonl(DATASET_PATH)
    tokenized_dataset = [
        tokenize_example(record, tokenizer)
        for record in records
    ]
    print(f"基础模型：{MODEL_ID}")
    print(f"已加载 {len(tokenized_dataset)} 条训练样本。")

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        dtype=dtype,
        low_cpu_mem_usage=True,
    )
    model.config.use_cache = False
    model.enable_input_require_grads()

    lora_config = LoraConfig(
        task_type=TaskType.CAUSAL_LM,
        target_modules=LORA_TARGET_MODULES,
        inference_mode=False,
        r=8,
        lora_alpha=32,
        lora_dropout=0.1,
    )
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    training_args = TrainingArguments(
        output_dir=str(OUTPUT_DIR),
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        num_train_epochs=5,
        learning_rate=3e-4,
        lr_scheduler_type="constant_with_warmup",
        warmup_steps=5,
        logging_steps=1,
        save_strategy="epoch",
        save_total_limit=2,
        gradient_checkpointing=True,
        bf16=use_bf16,
        fp16=use_fp16,
        report_to="none",
        seed=42,
    )
    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=tokenized_dataset,
        data_collator=DataCollatorForSeq2Seq(
            tokenizer=tokenizer,
            model=model,
            padding=True,
            label_pad_token_id=-100,
        ),
    )
    trainer.train()

    generate_samples(model, tokenizer, TEST_QUESTIONS)

    final_dir = OUTPUT_DIR / "final"
    trainer.save_model(str(final_dir))
    tokenizer.save_pretrained(final_dir)
    print(f"\nLoRA 适配器已保存：{final_dir}")


if __name__ == "__main__":
    main()
