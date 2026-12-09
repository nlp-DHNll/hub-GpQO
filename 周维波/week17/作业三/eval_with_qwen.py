"""用 Qwen 生成"没见过的问法"，再拿这些问法去测微调后的模型。

这才是真实评估：训练集里的问法当然答得对，关键是换一种问法还对不对。
Qwen 在这里只当"出题人"，被测模型是本地微调模型，两者不要混用。

用法：
    python eval_with_qwen.py --adapter output/qwen-agent-lora/adapter --num 12
    python eval_with_qwen.py --merged output/qwen-agent-lora/merged --num 12 --no-llm
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))  # 复用 public 的 QwenClient

from common.qwen import QwenClient  # noqa: E402

from build_dataset import (  # noqa: E402
    DL_ANSWER,
    IDENTITY_A,
    IDENTITY_Q,
    ML_A,
    ML_Q,
    DL_Q,
    SYSTEM,
)

INTENTS = {
    "identity": {"expect": "包含「我是Agent」", "seeds": IDENTITY_Q, "ref": IDENTITY_A[0]},
    "refuse": {"expect": "只回「我不知道」", "seeds": ML_Q, "ref": ML_A[0]},
    "detail": {"expect": "≥120 字的详细解释", "seeds": DL_Q, "ref": "深度学习是……"},
}

PROMPT = """下面是一类用户问题，请再生成 {n} 个不同问法的版本，模拟真实用户的口语表达。
要求：有的很短（2~8 字），有的是完整句子，有的带语气词，不要和原问题重复，不要编号，每行一个。

原问题示例：
{seeds}
"""


def ask_qwen_for_variants(intent: str, n: int) -> list[str]:
    seeds = "\n".join(f"- {q}" for q in INTENTS[intent]["seeds"][:6])
    text = QwenClient().chat(
        [{"role": "user", "content": PROMPT.format(n=n, seeds=seeds)}],
        temperature=0.9,
        max_tokens=600,
    )
    lines = [re.sub(r"^[\d、.\-\s]+", "", ln).strip() for ln in text.splitlines()]
    return [ln for ln in lines if 2 <= len(ln) <= 40][:n]


def judge(answer: str, intent: str) -> bool:
    if intent == "identity":
        return "Agent" in answer and len(answer) < 60
    if intent == "refuse":
        return "不知道" in answer and len(answer) < 20
    return len(answer) >= 120


def load_local(model_path: str, adapter: str | None):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(adapter or model_path, trust_remote_code=True)
    m = AutoModelForCausalLM.from_pretrained(
        model_path,
        torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="auto" if torch.cuda.is_available() else None,
        trust_remote_code=True,
    )
    if adapter:
        from peft import PeftModel

        m = PeftModel.from_pretrained(m, adapter)
    m.eval()
    return m, tok


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    p.add_argument("--adapter", default=None)
    p.add_argument("--merged", default=None)
    p.add_argument("--num", type=int, default=10, help="每个意图生成多少个新问法")
    p.add_argument("--no-llm", action="store_true", help="不调用 Qwen，改用内置变体")
    args = p.parse_args()

    model, tok = load_local(args.merged or args.model, None if args.merged else args.adapter)

    import torch

    results = {}
    for intent in INTENTS:
        if args.no_llm:
            questions = INTENTS[intent]["seeds"][: args.num]
        else:
            try:
                questions = ask_qwen_for_variants(intent, args.num)
            except Exception as exc:
                print(f"[warn] Qwen 出题失败（{exc}），改用内置问法")
                questions = INTENTS[intent]["seeds"][: args.num]

        rows = []
        for q in questions:
            messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": q}]
            text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            inputs = tok(text, return_tensors="pt").to(model.device)
            with torch.inference_mode():
                out = model.generate(
                    **inputs,
                    max_new_tokens=400,
                    do_sample=False,
                    pad_token_id=tok.pad_token_id or tok.eos_token_id,
                )
            answer = tok.decode(out[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True).strip()
            rows.append((q, answer, judge(answer, intent)))

        acc = sum(r[2] for r in rows) / max(len(rows), 1)
        results[intent] = acc
        print(f"\n=== {intent}（期望：{INTENTS[intent]['expect']}）准确率 {acc:.0%} ===")
        for q, a, ok in rows:
            print(f"  [{'✓' if ok else '✗'}] {q}  →  {a.replace(chr(10), ' ')[:40]}")

    print("\n汇总：" + " | ".join(f"{k}={v:.0%}" for k, v in results.items()))
    out_path = ROOT / "data" / "eval_result.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"结果已保存：{out_path}")


if __name__ == "__main__":
    main()