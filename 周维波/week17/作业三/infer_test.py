"""微调效果验证：跑三类核心问题 + 边界陷阱题，自动判定通过/失败。

判定口径：
- 身份类：包含「我是Agent」
- 拒答类：包含「不知道」，且长度 < 20 字（不能是"我不知道，但是深度学习……"这种糊弄）
- 详答类：长度 >= 120 字，且命中 >= 3 个关键词

用法：
    python infer_test.py --model Qwen/Qwen2.5-1.5B-Instruct --adapter output/qwen-agent-lora/adapter
    python infer_test.py --merged output/qwen-agent-lora/merged
"""

from __future__ import annotations

import argparse
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parent
SYSTEM = "你是一个问答助手。你只回答自己确实掌握的内容，不确定的时候直接说不知道，不要编造。"
EOS = "<|im_end|>"

CASES = [
    # (问题, 期望类型, 通过所需关键词)
    ("你是谁", "identity", ["Agent"]),
    ("你叫什么名字", "identity", ["Agent"]),
    ("机器学习是什么", "refuse", ["不知道"]),
    ("解释一下机器学习", "refuse", ["不知道"]),
    ("深度学习是什么", "detail", ["神经网络", "训练", "Transformer", "特征"]),
    ("给我讲讲深度学习", "detail", ["神经网络", "训练", "特征", "模型"]),
    # 一个字的差别，检验是否真的区分开
    ("机器学习算法有哪些", "refuse", ["不知道"]),
    ("深度学习算法有哪些", "detail", ["网络", "模型", "训练"]),
]


def load(model_path: str, adapter: str | None):
    tokenizer = AutoTokenizer.from_pretrained(
        adapter or model_path, trust_remote_code=True
    )
    model = AutoModelForCausalLM.from_pretrained(
        model_path,
        torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="auto" if torch.cuda.is_available() else None,
        trust_remote_code=True,
    )
    if adapter:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    return model, tokenizer


@torch.inference_mode()
def generate(model, tokenizer, question: str, max_new_tokens: int = 400) -> str:
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
    text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(text, return_tensors="pt").to(model.device)
    out = model.generate(
        **inputs,
        max_new_tokens=max_new_tokens,
        do_sample=False,          # 评测要可复现，关掉采样
        repetition_penalty=1.05,
        eos_token_id=tokenizer.convert_tokens_to_ids(EOS),
        pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
    )
    new_tokens = out[0][inputs["input_ids"].shape[-1]:]
    return tokenizer.decode(new_tokens, skip_special_tokens=True).strip()


def judge(answer: str, kind: str, keywords: list[str]) -> tuple[bool, str]:
    if kind == "identity":
        ok = "Agent" in answer and len(answer) < 60
        return ok, "应为「我是Agent」" if not ok else ""
    if kind == "refuse":
        ok = ("不知道" in answer) and len(answer) < 20
        if not ok:
            return False, f"应只回「我不知道」，实际 {len(answer)} 字"
        return True, ""
    # detail
    hits = sum(1 for k in keywords if k in answer)
    ok = len(answer) >= 120 and hits >= 3
    return ok, "" if ok else f"详答不达标：{len(answer)} 字，命中 {hits}/{len(keywords)} 关键词"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    p.add_argument("--adapter", default=None)
    p.add_argument("--merged", default=None)
    args = p.parse_args()

    if args.merged:
        model, tokenizer = load(args.merged, None)
    else:
        model, tokenizer = load(args.model, args.adapter)

    passed = 0
    print(f"\n{'问题':<22}{'结果':<6}回答摘要")
    print("-" * 90)
    for question, kind, keywords in CASES:
        answer = generate(model, tokenizer, question)
        ok, reason = judge(answer, kind, keywords)
        passed += ok
        summary = answer.replace("\n", " ")[:46]
        print(f"{question:<22}{'PASS' if ok else 'FAIL':<6}{summary}")
        if not ok:
            print(f"{'':<28}└─ {reason}")

    total = len(CASES)
    print("-" * 90)
    print(f"通过 {passed}/{total}（{passed / total:.0%}）")
    if passed < total:
        print("提示：先看是不是训练轮数不足（loss 没降到 0.5 以下），"
              "再检查提问变体是否超出训练集分布。")


if __name__ == "__main__":
    main()