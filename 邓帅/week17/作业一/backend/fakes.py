"""离线假客户端：MOCK_MODE 与测试共用，方法签名与真实客户端一致，任何情况都不触网。"""

from __future__ import annotations

from collections.abc import AsyncIterator

from jev_client import JEVError
from schemas import AgentSpec, RoutingDecision

# 字典顺序即优先级：退换货 > 售后 > 物流 > 售前（买 / 价格 这类售前词最泛，常与其他类别共现）
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "return_exchange": ("退货", "换货", "退款"),
    "aftersale": ("坏", "故障", "维修", "保修", "失灵"),
    "logistics": ("发货", "快递", "物流", "配送", "到货", "什么时候到"),
    "presale": ("推荐", "买", "价格", "优惠", "参数"),
}
SHOPPING_INTENT_KEYWORDS = ("订单", "下单", "商品", "店铺")

FAKE_REPLIES = {
    "presale": "【演示】我是售前客服 Agent。500 元以内可以看 A、B 两款耳机：A 续航好，B 佩戴轻。具体价格和库存以商品页为准。",
    "aftersale": "【演示】我是售后客服 Agent。按键失灵请先断电重启；仍未恢复请在订单页申请售后并附照片，我们安排检测或换新。",
    "logistics": "【演示】我是物流客服 Agent。现货一般 48 小时内发货，发货后可在订单页查看快递单号和进度。",
    "return_exchange": "【演示】我是退换货客服 Agent。签收 7 天内可无理由退货：订单页点“申请退货”，审核通过后寄回，验收后 1–3 个工作日退款。",
}


class FakeJEVClient:
    """关键词规则版路由：多组类别词同时命中时按优先级取第一组。"""

    def __init__(self, error: str | None = None):
        self.error = error

    def decide(self, question: str) -> RoutingDecision:
        if self.error:
            raise JEVError(self.error)
        hit = [
            key
            for key, words in CATEGORY_KEYWORDS.items()
            if any(word in question for word in words)
        ]
        shopping = bool(hit) or any(word in question for word in SHOPPING_INTENT_KEYWORDS)
        category = hit[0] if hit else "other"
        options = [*CATEGORY_KEYWORDS, "other"]
        if hit:
            probabilities = {key: (0.95 if key == category else 0.0125) for key in options}
        else:
            probabilities = {key: 0.2 for key in options}
        return RoutingDecision(
            is_shopping=0.99 if shopping else 0.02,
            category=category,
            confidence=0.95 if hit else 0.2,
            probabilities=probabilities,
            latency_ms=88.0,
            input_tokens=260,
        )


class FakeLLMClient:
    """按 Agent key 返回固定话术并记录调用次数。"""

    def __init__(self):
        self.calls: list[str] = []

    async def stream_reply(self, spec: AgentSpec, question: str) -> AsyncIterator[str]:
        self.calls.append(spec.key)
        text = FAKE_REPLIES[spec.key]
        for start in range(0, len(text), 4):
            yield text[start : start + 4]
