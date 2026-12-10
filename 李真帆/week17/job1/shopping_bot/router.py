from __future__ import annotations

from dataclasses import dataclass

from shopping_bot.decision import Decision

UNKNOWN_REPLY = "不知道"
FALLBACK_REPLY = "这个问题我处理不了，请联系人工客服。"

AGENT_NAMES = {
    "presale": "售前Agent",
    "aftersale": "售后Agent",
    "logistics": "物流Agent",
    "returns": "退换货Agent",
}
CATEGORY_LABELS = {
    "presale": "售前",
    "aftersale": "售后",
    "logistics": "物流",
    "returns": "退换货",
    "other": "其他",
}


@dataclass
class RouteResult:
    action: str  # "unknown" | "fallback" | "agent"
    agent: str | None  # presale / aftersale / logistics / returns
    reply: str | None  # 固定话术（unknown / fallback 时非空）
    decision: Decision

    @property
    def tag(self) -> str:
        if self.action == "agent":
            return AGENT_NAMES[self.agent]
        return "人工客服" if self.action == "fallback" else "非购物"

    @property
    def trace(self) -> str:
        d = self.decision
        if not d.is_shopping:
            return f"非购物 {1 - d.shopping_prob:.2f} → {UNKNOWN_REPLY}"
        cat = CATEGORY_LABELS.get(d.category, d.category)
        cat_prob = d.category_probs.get(d.category, 0.0)
        tail = self.tag if self.action == "agent" else "人工客服"
        return f"购物相关 {d.shopping_prob:.2f} → {cat} {cat_prob:.2f} → {tail}"


def route(decision: Decision) -> RouteResult:
    if not decision.is_shopping:
        return RouteResult("unknown", None, UNKNOWN_REPLY, decision)
    if decision.category in AGENT_NAMES:
        return RouteResult("agent", decision.category, None, decision)
    return RouteResult("fallback", None, FALLBACK_REPLY, decision)
