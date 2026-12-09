"""Qwen LoRA 微调脚本（参考 04_Lora微调Qwen.py 的写法，补了三处关键工程细节）。

与常见教学脚本的区别：
1. **只对答案算 loss**：prompt 部分 labels 置 -100。否则模型会去学"怎么提问"，
   小数据集下尤其容易把答案学糊。
2. **显式加 EOS**：不加的话模型学不会停，"我不知道"后面会继续胡写。
3. **按 token 截断而非按字数**：避免中文长答案被截掉一半，导致详答变半句。

依赖：
    pip install torch transformers peft datasets accelerate

单卡 24G 可跑 Qwen2.5-1.5B；显存不足就减小 batch 或换 0.5B。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import torch
from datasets import load_dataset
from peft import LoraConfig, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)

ROOT = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    p.add_argument("--train-file", default=str(ROOT / "data" / "train.jsonl"))
    p.add_argument("--dev-file", default=str(ROOT / "data" / "dev.jsonl"))
    p.add_argument("--output-dir", default=str(ROOT / "output" / "qwen-agent-lora"))
    p.add_argument("--epochs", type=float, default=8.0)
    p.add_argument("--batch-size", type=int, default=2)
    p.add_argument("--grad-accum", type=int, default=4)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--max-len", type=int, default=1024)
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--lora-alpha", type=int, default=32)
    p.add_argument("--lora-dropout", type=float, default=0.05)
    p.add_argument("--merge", action="store_true", help="训练完把 LoRA 合并进基座再保存")
    return p.parse_args()


def build_example(tokenizer, rec: dict, max_len: int) -> dict:
    """把一条 alpaca 样本转成 input_ids / labels，prompt 部分不参与 loss。"""
    messages = []
    if rec.get("system"):
        messages.append({"role": "system", "content": rec["system"]})
    user_text = rec["instruction"]
    if rec.get("input"):
        user_text += "\n" + rec["input"]
    messages.append({"role": "user", "content": user_text})

    prompt_text = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    answer_text = rec["output"] + tokenizer.eos_token  # 关键：显式 EOS

    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    answer_ids = tokenizer(answer_text, add_special_tokens=False)["input_ids"]

    input_ids = (prompt_ids + answer_ids)[:max_len]
    labels = ([-100] * len(prompt_ids) + answer_ids)[:max_len]

    return {
        "input_ids": input_ids,
        "attention_mask": [1] * len(input_ids),
        "labels": labels,
    }


def main() -> None:
    args = parse_args()

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    model = AutoModelForCausalLM.from_pretrained(
        args.model,
        torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="auto" if torch.cuda.is_available() else None,
        trust_remote_code=True,
    )
    model.config.use_cache = False

    lora_config = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=args.lora_dropout,
        bias="none",
        task_type="CAUSAL_LM",
        # Qwen2 系列的线性层名；只训注意力+MLP 的投影层就够了
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    raw = load_dataset(
        "json",
        data_files={"train": args.train_file, "dev": args.dev_file},
    )
    tokenized = raw.map(
        lambda r: build_example(tokenizer, r, args.max_len),
        remove_columns=raw["train"].column_names,
        desc="tokenizing",
    )

    collator = DataCollatorForSeq2Seq(
        tokenizer=tokenizer,
        model=model,
        padding=True,
        label_pad_token_id=-100,
    )

    training_args = TrainingArguments(
        output_dir=args.output_dir,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_ratio=0.1,
        logging_steps=5,
        eval_strategy="epoch",
        save_strategy="epoch",
        save_total_limit=2,
        bf16=torch.cuda.is_available() and torch.cuda.is_bf16_supported(),
        fp16=torch.cuda.is_available() and not torch.cuda.is_bf16_supported(),
        gradient_checkpointing=True,
        report_to="none",
        remove_unused_columns=False,
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=tokenized["train"],
        eval_dataset=tokenized["dev"],
        data_collator=collator,
    )
    trainer.train()

    adapter_dir = os.path.join(args.output_dir, "adapter")
    trainer.save_model(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    print(f"LoRA adapter 已保存：{adapter_dir}")

    if args.merge:
        merged_dir = os.path.join(args.output_dir, "merged")
        merged = model.merge_and_unload()
        merged.save_pretrained(merged_dir, safe_serialization=True)
        tokenizer.save_pretrained(merged_dir)
        print(f"合并后的完整模型已保存：{merged_dir}")

    with open(os.path.join(args.output_dir, "train_meta.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"model": args.model, "epochs": args.epochs, "lr": args.lr,
             "lora_r": args.lora_r, "lora_alpha": args.lora_alpha, "max_len": args.max_len},
            f, ensure_ascii=False, indent=2,
        )


if __name__ == "__main__":
    main()