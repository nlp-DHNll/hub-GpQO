"""重判提示词：按问题限定合法 label，要求严格 JSON。"""

from __future__ import annotations

from typing import Literal

Question = Literal["is_shopping", "intent"]

LEGAL_LABELS: dict[Question, tuple[str, ...]] = {
    "is_shopping": ("shopping", "not_shopping"),
    "intent": ("presale", "aftersale", "logistics", "return"),
}

QUESTION_TEXT: dict[Question, str] = {
    "is_shopping": "该用户输入是否与购物（售前/售后/物流/退换货）相关？",
    "intent": "该购物问题的首要意图是哪一类？",
}


def build_rejudge_messages(
    question: Question, user_input: str, history: list[dict] | None = None
) -> list[dict[str, str]]:
    labels = " / ".join(LEGAL_LABELS[question])
    history_text = "\n".join(
        f"{message.get('role')}: {message.get('content')}"
        for message in (history or [])
        if message.get("content")
    ) or "（无）"
    system = (
        "你是购物客服的意图重判器。只输出严格 JSON，不要解释、不要 Markdown 代码块。"
        f'格式：{{"label": "<{labels}>", "confidence": <0 到 1 的小数>}}'
    )
    user = (
        f"待判问题：{QUESTION_TEXT[question]}\n"
        f"最近对话：\n{history_text}\n"
        f"本轮用户输入：{user_input}"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def main() -> None:
    for message in build_rejudge_messages(
        "intent", "那运费谁出？", [{"role": "user", "content": "我想退货"}]
    ):
        print(f"[{message['role']}] {message['content']}")


if __name__ == "__main__":
    main()
