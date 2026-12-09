"""第一步：判定"是否购物相关"，第二步：判定属于售前 / 售后 / 物流 / 退换货。

两个判断合并到同一次 Jev 调用里完成——决策模型单次前向就能并行回答多个问题，
所以"是否相关 + 属于哪类"只花一次延迟（约 50~150ms）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from common.jev import (
    Choice,
    DecisionClient,
    Noul,
    Score,
    choice_q,
    log_decision,
    noul_q,
    score_q,
)

# 四类业务场景的判定标准。criteria 的措辞直接决定分类边界，写得越具体越稳。
CATEGORY_CRITERIA: dict[str, str] = {
    "presale": "售前咨询：下单前的商品参数、规格尺码、材质对比、价格优惠、库存、是否适合我的场景、怎么选型",
    "aftersale": "售后咨询：已付款或已签收后的商品质量问题、破损、故障、功能不会用、保修维修、安装指导",
    "logistics": "物流咨询：什么时候发货、快递到哪了、运单号、物流停滞或错送、配送范围、改地址、签收异常",
    "return": "退换货：我要退货、换货、退款、取消订单、退差价、七天无理由、寄回地址、退款到账时间",
    "out_of_scope": "与购物客服无关：闲聊、天气、写代码、翻译、讲故事、问你是谁、其他行业咨询",
}

# 业务目标：决定 Agent 回答的落点（只做咨询 / 要推进到下单 / 要安抚并给方案）
GOAL_CRITERIA: dict[str, str] = {
    "inform": "用户只是想知道信息，回答清楚即可",
    "decide": "用户在犹豫，需要帮他做购买决策",
    "complain": "用户在表达不满或催促，需要先安抚再给方案",
    "execute": "用户要求具体动作，如退款、改地址、催发货，需要给出可执行步骤",
}

SCORE_LEGEND = [
    "完全不影响使用，随便问问",
    "略有不便，但可以等或可以自己解决",
    "影响正常使用，需要尽快处理",
    "已造成损失或强烈不满，可能流失或投诉",
]

OUT_OF_SCOPE_REPLY = "抱歉，这个问题我不太清楚，我这边只能帮你处理购物相关的事情。"


@dataclass
class RouteResult:
    category: str          # presale / aftersale / logistics / return / out_of_scope
    confidence: float
    goal: str = "inform"
    severity: float = 1.0
    is_shopping: bool = True
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.is_shopping and self.category != "out_of_scope"


class ShopRouter:
    """Jev 路由器：一次调用产出 4 个判断（是否购物 / 类型 / 用户目标 / 严重度）。"""

    def __init__(
        self,
        client: DecisionClient | None = None,
        shopping_threshold: float = 0.6,
        confidence_threshold: float = 0.45,
    ) -> None:
        self.client = client or DecisionClient()
        self.shopping_threshold = shopping_threshold
        # 分类置信度太低时不硬猜，直接按"不知道"处理，避免答非所问
        self.confidence_threshold = confidence_threshold

    def route(self, text: str) -> RouteResult:
        result = self.client.decide(
            state={"channel": "web_chat", "user_message": text},
            questions={
                "is_shopping": noul_q(
                    "这段话是否属于电商购物客服场景？判断标准：用户在咨询商品本身、"
                    "购买流程、订单、支付、物流、售后或退换货，才算相关；"
                    "闲聊、常识问答、写作、编程、翻译、情感倾诉、其他行业问题都算不相关。"
                ),
                "category": choice_q("这条购物咨询应该交给哪个业务团队处理？", CATEGORY_CRITERIA),
                "goal": choice_q("用户此刻最主要的诉求是什么？", GOAL_CRITERIA),
                "severity": score_q("这条咨询的紧急/严重程度如何？", SCORE_LEGEND),
            },
        )
        log_decision("shop", result)

        is_shopping: Noul = result["is_shopping"]
        category: Choice = result["category"]
        goal: Choice | None = result.get("goal")  # type: ignore[assignment]
        severity: Score | None = result.get("severity")  # type: ignore[assignment]

        if is_shopping.probability < self.shopping_threshold or category.choice == "out_of_scope":
            return RouteResult(
                category="out_of_scope",
                confidence=1.0 - is_shopping.probability,
                is_shopping=False,
                detail="非购物场景，直接回不知道",
            )

        if category.confidence < self.confidence_threshold:
            # 低置信度：退回人工或让用户澄清，而不是让 Agent 瞎答
            return RouteResult(
                category="out_of_scope",
                confidence=category.confidence,
                is_shopping=True,
                detail=f"分类置信度过低({category.confidence:.2f})，建议澄清或转人工",
            )

        return RouteResult(
            category=category.choice,
            confidence=category.confidence,
            goal=goal.choice if goal else "inform",
            severity=severity.score if severity else 1.0,
            is_shopping=True,
            detail=is_shopping.probability.__format__(".2f"),
        )


class MockShopRouter:
    """离线演示用路由器：用关键词规则模拟 Jev 的输出，方便没有 Key 时跑通全流程。"""

    SHOP_WORDS = (
        "订单", "下单", "快递", "物流", "发货", "退货", "退款", "换货", "尺码", "材质",
        "多少钱", "优惠", "包邮", "库存", "保质期", "保修", "发票", "签收", "色差",
        "羽绒服", "外套", "鞋", "锅", "衣服", "能穿", "能退", "退吗",
    )
    RULES: list[tuple[str, tuple[str, ...]]] = [
        ("return", ("退货", "退款", "换货", "取消订单", "退差价", "七天无理由", "寄回", "能退", "退吗", "不要了")),
        ("logistics", ("快递", "物流", "发货", "运单", "到哪", "签收", "改地址", "配送")),
        ("aftersale", ("坏了", "破损", "故障", "不能用", "保修", "维修", "漏", "质量", "不会用", "不粘", "用了两天")),
        ("presale", ("尺码", "材质", "多少钱", "优惠", "库存", "适合", "哪款", "区别", "颜色", "能穿")),
    ]

    def route(self, text: str) -> RouteResult:
        hit = [w for w in self.SHOP_WORDS if w in text]
        if not hit:
            return RouteResult(category="out_of_scope", confidence=0.95, is_shopping=False,
                               detail="mock: 无购物关键词")
        for cat, words in self.RULES:
            if any(w in text for w in words):
                return RouteResult(category=cat, confidence=0.88, goal="inform", severity=1.6,
                                   detail="mock: 关键词命中 " + ",".join(words[:2]))
        return RouteResult(category="presale", confidence=0.55, goal="inform", severity=1.0,
                           detail="mock: 兜底归入售前")


def build_router(mock: bool = False, client: DecisionClient | None = None):
    return MockShopRouter() if mock else ShopRouter(client=client)