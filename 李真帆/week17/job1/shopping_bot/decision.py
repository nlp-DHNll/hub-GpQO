from __future__ import annotations

from dataclasses import dataclass, field

import requests

from shopping_bot import config


class DecisionError(RuntimeError):
    pass


@dataclass
class Decision:
    is_shopping: bool
    shopping_prob: float
    category: str
    category_probs: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0


QUESTIONS = {
    "is_shopping": {
        "type": "noul",
        "instructions": (
            "用户提问是否与电商购物直接相关"
            "（商品、价格、下单、支付、发货、物流配送、售后、退换货、退款）？"
            "闲聊、天气、编程等均算无关。"
        ),
        "criteria": {"true": "购物相关", "false": "与购物无关"},
    },
    "category": {
        "type": "choice",
        "instructions": "若提问与购物相关，判断属于哪类购物服务问题。",
        "criteria": {
            "presale": "售前：商品介绍、规格参数、尺码、价格与优惠、库存、比价推荐、购买建议",
            "aftersale": "售后：商品使用、安装、故障保修、维修、质量投诉、发票",
            "logistics": "物流：发货时间、快递查询、配送进度、运费、修改地址、签收",
            "returns": "退换货：退货、换货、退款、退款进度、七天无理由、退货运费",
            "other": "与购物相关但不属于以上四类",
        },
    },
}


def build_state(question: str, history: list[dict] | None = None) -> str:
    lines = []
    if history:
        lines.append("【对话记录】")
        for turn in history[-6:]:
            who = "用户" if turn["role"] == "user" else "客服"
            lines.append(f"{who}: {turn['content']}")
    lines.append("【本轮提问】")
    lines.append(question)
    return "\n".join(lines)


def decide(question: str, history: list[dict] | None = None) -> Decision:
    payload = {
        "model": config.DECISION_MODEL,
        "state": build_state(question, history),
        "questions": QUESTIONS,
    }
    resp = requests.post(
        config.DECISION_URL,
        headers={"Authorization": f"Bearer {config.DASHSCOPE_API_KEY}"},
        json=payload,
        timeout=30,
    )
    if resp.status_code != 200:
        raise DecisionError(f"decision http {resp.status_code}: {resp.text[:200]}")
    answers = resp.json()["answers"]
    shopping_prob = float(answers["is_shopping"]["noul"])
    cat = answers["category"]
    probs = {k: float(v) for k, v in cat.get("probabilities", {}).items()}
    return Decision(
        is_shopping=shopping_prob >= config.SHOPPING_THRESHOLD,
        shopping_prob=shopping_prob,
        category=cat["choice"],
        category_probs=probs,
        confidence=float(cat.get("confidence", 0.0)),
    )
