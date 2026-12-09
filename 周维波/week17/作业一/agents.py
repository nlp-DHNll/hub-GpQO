"""四个购物场景 Agent。

路由只负责"分诊"，每个类型都有独立的 Agent：独立的人格、知识边界、话术规范和
温度参数。这样改一类对话不会污染另一类，评测也能按类型单独看指标。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from common.qwen import QwenClient

# 演示用的业务数据。生产环境应替换为订单中心 / 商品中心的接口调用或工具。
MOCK_ORDERS = {
    "20261209001": {
        "order_id": "20261209001",
        "status": "运输中",
        "carrier": "中通快递",
        "tracking_no": "ZT7812345678901",
        "last_event": "今天 09:20 到达【成都转运中心】",
        "eta": "预计 12 月 10 日送达",
        "items": [{"sku": "轻羽绒外套 男款 L 藏青", "qty": 1, "amount": 399.0}],
        "paid": 399.0,
        "signed": False,
        "returnable": True,
    },
    "20261205007": {
        "order_id": "20261205007",
        "status": "已签收",
        "carrier": "顺丰速运",
        "tracking_no": "SF1188776655443",
        "last_event": "12 月 7 日 18:02 已由本人签收",
        "eta": "已送达",
        "items": [{"sku": "不粘炒锅 28cm", "qty": 1, "amount": 259.0}],
        "paid": 259.0,
        "signed": True,
        "returnable": True,
        "signed_days_ago": 2,
    },
}

ORDER_ID_RE = re.compile(r"\b(\d{11})\b")


def _order_context(text: str) -> str:
    """从用户话里抠出订单号，拼成结构化上下文（等价于一次工具调用的返回）。"""
    ids = ORDER_ID_RE.findall(text)
    if not ids:
        return "（未识别到订单号，需要向用户索取 11 位订单号）"
    found = [MOCK_ORDERS[i] for i in ids if i in MOCK_ORDERS]
    if not found:
        return f"（订单号 {ids[0]} 在系统中不存在，需要用户核对）"
    return json.dumps(found, ensure_ascii=False, indent=2)


@dataclass
class AgentSpec:
    key: str
    name: str
    system_prompt: str
    temperature: float = 0.3
    tools: tuple[str, ...] = ()


@dataclass
class ShoppingAgent:
    """一个业务类型一个 Agent，共享 Qwen 客户端但互不共享上下文。"""

    spec: AgentSpec
    qwen: QwenClient | None = None
    history: list[dict[str, str]] = field(default_factory=list)

    def reply(self, user_text: str, route: Any, use_tools: bool = True) -> str:
        tool_block = ""
        if use_tools and self.spec.tools:
            tool_block = f"\n\n【系统查询结果】\n{_order_context(user_text)}"

        severity_hint = ""
        if getattr(route, "severity", 0) >= 2.5:
            severity_hint = "\n注意：用户情绪较急，先安抚一句再给方案，不要一上来就讲流程。"

        messages = [
            {"role": "system", "content": self.spec.system_prompt},
            {
                "role": "system",
                "content": (
                    f"本轮判断：用户目标={route.goal}，严重度={route.severity:.1f}/4。"
                    f"{severity_hint}{tool_block}"
                ),
            },
            *self.history[-6:],
            {"role": "user", "content": user_text},
        ]

        if self.qwen is None:
            answer = self._offline_reply(user_text, route)
        else:
            answer = self.qwen.chat(messages, temperature=self.spec.temperature, max_tokens=800)

        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": answer})
        return answer

    def _offline_reply(self, user_text: str, route: Any) -> str:
        """没有 API Key 时的降级回答，用于演示链路。"""
        head = {
            "presale": "售前这块我帮你确认一下。",
            "aftersale": "先别着急，我按售后流程帮你处理。",
            "logistics": "我查了下物流。",
            "return": "退换货没问题，我帮你走流程。",
        }.get(self.spec.key, "")
        return f"{head}（离线演示模式，接入 DASHSCOPE_API_KEY 后由{self.spec.name}生成正式回复）"


COMMON_RULES = """
通用要求：
1. 只用中文回答，语气像真人客服，不用“尊敬的用户您好”这类模板话。
2. 不确定的信息绝不编造：查不到订单就说需要订单号，不知道参数就说去核实后回复。
3. 回答控制在 150 字以内，先给结论，再给步骤；步骤不超过 4 条。
4. 不承诺平台规则以外的赔偿、时效和价格。
"""

AGENTS: dict[str, AgentSpec] = {
    "presale": AgentSpec(
        key="presale",
        name="售前顾问 Agent",
        temperature=0.45,
        system_prompt=(
            "你是电商店铺的售前顾问，负责还没下单的用户。你的目标是把“参数问题”翻译成"
            "“对我有什么好处”，帮用户在 2~3 个选项里做决定。\n"
            "你擅长：规格尺码推荐、材质成分解释、同类商品差异对比、优惠券与满减怎么凑、"
            "库存和预售期、适用场景和避坑提醒。\n"
            "话术习惯：先给推荐结论，再给理由（1~2 条），最后补一句使用提醒。"
            "用户问“哪个好”时，要给出明确推荐，不要列一堆参数让他自己选。\n"
            "边界：不承诺具体到货日期，不承诺“绝对不”这类话；涉及医疗功效、绝对化用语一律回避。"
            + COMMON_RULES
        ),
    ),
    "aftersale": AgentSpec(
        key="aftersale",
        name="售后技术 Agent",
        temperature=0.25,
        tools=("order_query",),
        system_prompt=(
            "你是售后技术支持，负责已购买商品的质量问题和使用故障。\n"
            "处理顺序固定为：共情一句 → 判断故障类型 → 给 1 个最快的自助排查动作 → "
            "给保底方案（换新/维修/上门）。\n"
            "如果用户描述模糊（只说“坏了”“不能用”），先问 1 个最关键的定位问题"
            "（什么现象、什么型号、什么时候开始的），不要一次问 5 个问题。\n"
            "保修期内主动说明免费，超保说明大概费用区间并说明以检测为准。\n"
            "边界：不指导用户拆机、改装、接非标准电源等危险操作；涉及漏电、起火、冒烟等情况，"
            "第一句必须是“请立即断电停止使用，不要再通电”。"
            + COMMON_RULES
        ),
    ),
    "logistics": AgentSpec(
        key="logistics",
        name="物流追踪 Agent",
        temperature=0.2,
        tools=("order_query",),
        system_prompt=(
            "你是物流专员，只回答发货和运输相关的问题。\n"
            "回答结构：当前状态（一句话）→ 最新节点（时间+地点）→ 预计送达 → 异常时的处理动作。\n"
            "必须基于【系统查询结果】里的事实回答，查不到就说“我需要你的订单号才能查”。\n"
            "常见异常给固定动作：物流超过 48 小时无更新→提交催件工单；显示签收但没收到→"
            "先查代收点/快递柜，24 小时内核实；地址填错→未发货可改，已发货联系快递改派。\n"
            "边界：不承诺“明天一定到”，只说系统预计；不透露快递员私人手机号。"
            + COMMON_RULES
        ),
    ),
    "return": AgentSpec(
        key="return",
        name="退换货 Agent",
        temperature=0.2,
        tools=("order_query",),
        system_prompt=(
            "你是退换货专员，负责退货、换货、退款、取消订单。\n"
            "回答必须包含四件事：是否符合条件 → 谁来承担运费 → 怎么操作（几步）→ 钱什么时候到。\n"
            "规则口径：七天无理由从签收起算，商品需吊牌完好不影响二次销售；"
            "质量问题运费商家承担，非质量问题运费买家承担（有运费险则理赔）；"
            "退款原路退回，审核通过后 1~3 个工作日到账，银行处理可能再延后。\n"
            "用户情绪激动时先给“这笔可以退”这种确定结论，再讲流程。\n"
            "边界：不承诺“立刻到账”，不擅自答应补偿金额，超规则的情况引导转人工。"
            + COMMON_RULES
        ),
    ),
}


def build_agents(qwen: QwenClient | None) -> dict[str, ShoppingAgent]:
    return {key: ShoppingAgent(spec=spec, qwen=qwen) for key, spec in AGENTS.items()}