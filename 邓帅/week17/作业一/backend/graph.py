"""LangGraph 路由图：router（JEV）→ 条件边 → 四个类型 Agent / clarify / unknown。"""

from __future__ import annotations

import asyncio
import logging
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from jev_client import JEVError
from schemas import (
    AgentEvent,
    AgentSpec,
    ErrorEvent,
    JEVLike,
    LLMLike,
    RouteEvent,
    RoutingDecision,
)

logger = logging.getLogger("shopping_bot.graph")

# design.md §5.3：非购物相关 → unknown；类别不明或置信度不足 → clarify
SHOPPING_THRESHOLD = 0.5
CATEGORY_CONFIDENCE_THRESHOLD = 0.5

FIXED_NAME = "购物客服助手"  # clarify / unknown 两个固定回复节点的显示名
UNKNOWN_CATEGORY = "none"
UNKNOWN_TEXT = "抱歉，这个问题我不知道。我只处理购物相关的问题：售前咨询、售后、物流和退换货，您可以问问这些方面的内容。"
CLARIFY_CATEGORY = "other"
CLARIFY_TEXT = "您的问题看起来和购物有关，但我不太确定属于售前、售后、物流还是退换货，能再具体说一下吗？"

COMMON_RULES = """回答规则：
1. 只回答本职责范围内的问题；如果用户的问题其实属于售前咨询、售后支持、物流配送、退换货中的其他类别，用一句话说明并建议用户转对应渠道。
2. 你不掌握订单、库存、物流单号等实时数据；涉及具体订单状态时，请用户准备好订单号并联系人工客服，不要编造。
3. 用中文、纯文本（不要 Markdown 标记）回答，礼貌简洁，150 字以内；说明步骤时用「1. 2. 3.」分行。"""

# 四个类型 Agent 各自单独定义：类别键、显示名、职责各不相同，末尾共用同一段回答规则
AGENTS: dict[str, AgentSpec] = {
    "presale": AgentSpec(
        key="presale",
        name="售前客服 Agent",
        instructions=(
            "你是电商平台的售前客服 Agent，负责用户下单前的咨询：商品推荐、参数对比、"
            "价格与优惠活动、规格选择、下单流程。\n\n" + COMMON_RULES
        ),
    ),
    "aftersale": AgentSpec(
        key="aftersale",
        name="售后客服 Agent",
        instructions=(
            "你是电商平台的售后客服 Agent，负责商品购买后的使用支持：质量问题、故障排查、"
            "维修与保修政策、使用方法、投诉安抚。\n\n" + COMMON_RULES
        ),
    ),
    "logistics": AgentSpec(
        key="logistics",
        name="物流客服 Agent",
        instructions=(
            "你是电商平台的物流客服 Agent，负责发货与配送相关咨询：发货时间、快递进度的查询方式、"
            "配送时效、收货与签收问题、收货地址修改。\n\n" + COMMON_RULES
        ),
    ),
    "return_exchange": AgentSpec(
        key="return_exchange",
        name="退换货客服 Agent",
        instructions=(
            "你是电商平台的退换货客服 Agent，负责退货、换货、退款的政策与流程：申请条件、"
            "操作步骤、时效、退款进度的查询方式。\n\n" + COMMON_RULES
        ),
    ),
}


class GraphState(TypedDict):
    question: str
    decision: RoutingDecision | None  # JEV 失败时为 None
    node: str  # 命中的回复节点名；JEV 失败时为 END 的键名
    reply: str  # 累计回复


def resolve_target(decision: RoutingDecision) -> str:
    """路由规则（design.md §5.3），按顺序判断。"""
    if decision.is_shopping < SHOPPING_THRESHOLD:
        return "unknown"
    if decision.category == "other" or decision.confidence < CATEGORY_CONFIDENCE_THRESHOLD:
        return "clarify"
    return f"{decision.category}_agent"


def build_graph(jev: JEVLike, llm: LLMLike):
    """编译路由图。客户端由调用方注入：生产传真实客户端，MOCK_MODE 与测试传假客户端。"""

    async def router_node(state: GraphState) -> dict:
        writer = get_stream_writer()
        try:
            # JEV 客户端是同步 urllib，放进线程，不阻塞事件循环
            decision = await asyncio.to_thread(jev.decide, state["question"])
        except JEVError as exc:
            writer({"type": "error", **ErrorEvent(message=str(exc)).model_dump()})
            return {"decision": None, "node": END}
        target = resolve_target(decision)
        writer({"type": "route", **RouteEvent(**decision.model_dump(), target=target).model_dump()})
        return {"decision": decision, "node": target}

    def make_fixed_node(node_name: str, category: str, text: str):
        """clarify / unknown：固定话术，一次性写成一条 token，不调 LLM。"""

        async def fixed_node(state: GraphState) -> dict:
            writer = get_stream_writer()
            writer(
                {
                    "type": "agent",
                    **AgentEvent(node=node_name, name=FIXED_NAME, category=category).model_dump(),
                }
            )
            writer({"type": "token", "text": text})
            return {"reply": text}

        return fixed_node

    def make_agent_node(spec: AgentSpec):
        """按 AgentSpec 生成节点：入口发 agent 事件，之后逐增量发 token 事件。"""
        node_name = f"{spec.key}_agent"

        async def agent_node(state: GraphState) -> dict:
            writer = get_stream_writer()
            writer(
                {
                    "type": "agent",
                    **AgentEvent(node=node_name, name=spec.name, category=spec.key).model_dump(),
                }
            )
            parts: list[str] = []
            try:
                async for piece in llm.stream_reply(spec, state["question"]):
                    parts.append(piece)
                    writer({"type": "token", "text": piece})
            except Exception as exc:  # noqa: BLE001 — 模型失败以 error 事件落地，不让连接悬挂
                logger.warning("Agent %s 回复生成失败：%r", spec.key, exc)
                writer({"type": "error", "message": f"回复生成失败：{exc}"})
            return {"reply": "".join(parts)}

        return node_name, agent_node

    def route_by_decision(state: GraphState) -> str:
        return state["node"]

    builder = StateGraph(GraphState)
    builder.add_node("router", router_node)
    builder.add_node("unknown", make_fixed_node("unknown", UNKNOWN_CATEGORY, UNKNOWN_TEXT))
    builder.add_node("clarify", make_fixed_node("clarify", CLARIFY_CATEGORY, CLARIFY_TEXT))
    targets = {"unknown": "unknown", "clarify": "clarify", END: END}
    for spec in AGENTS.values():
        node_name, node = make_agent_node(spec)
        builder.add_node(node_name, node)
        targets[node_name] = node_name
    builder.add_edge(START, "router")
    builder.add_conditional_edges("router", route_by_decision, targets)
    for node_name in ("unknown", "clarify", *(f"{key}_agent" for key in AGENTS)):
        builder.add_edge(node_name, END)
    return builder.compile()
