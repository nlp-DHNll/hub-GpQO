"""Agent：工具失败回退映射章节、禁止编造、无工具 Agent 空映射。"""

from __future__ import annotations

from pathlib import Path

import pytest

from shopbot.agents import aftersale as aftersale_mod
from shopbot.agents import base as base_mod
from shopbot.agents import presale as presale_mod
from shopbot.agents import return_exchange as return_mod
from shopbot.agents.registry import build_registry
from shopbot.clients.llm_client import ChatResult, ToolCall
from shopbot.config.schema import INTENT_NAMES
from shopbot.tools.registry import ToolRegistry
from shopbot.utils.faq_loader import load_all


@pytest.fixture
def docs(faq_dir: Path):
    return load_all(faq_dir)


def test_inventory_failure_uses_stock_section_only(docs) -> None:
    agent = presale_mod.PresaleAgent(faq=docs["presale"])
    answer = agent.fallback_answer("check_inventory")
    assert "该项查询暂不可用" in answer
    assert "库存与补货是实时数据" in answer
    assert "先确认预算" not in answer


def test_restock_maps_to_same_section(docs) -> None:
    agent = presale_mod.PresaleAgent(faq=docs["presale"])
    assert "库存与补货是实时数据" in agent.fallback_answer("check_restock")


@pytest.mark.parametrize(
    ("tool", "marker"),
    [
        ("query_order", "常见状态：待付款"),
        ("create_ticket", "工单适用于"),
        ("check_warranty", "保修范围与期限"),
    ],
)
def test_aftersale_tool_mappings(docs, tool: str, marker: str) -> None:
    agent = aftersale_mod.AftersaleAgent(faq=docs["aftersale"])
    answer = agent.fallback_answer(tool)
    assert "该项查询暂不可用" in answer
    assert marker in answer


def test_unknown_tool_rejected(docs) -> None:
    agent = presale_mod.PresaleAgent(faq=docs["presale"])
    with pytest.raises((KeyError, ValueError)):
        agent.fallback_answer("drop_table")


def test_return_agent_injects_full_faq_without_tools(docs) -> None:
    agent = return_mod.ReturnExchangeAgent(faq=docs["return"])
    assert agent.faq.tool_fallback == {}
    assert "7 天无理由退货" in agent.system_prompt
    assert "运费险" in agent.system_prompt
    assert "已拆封的个护" in agent.system_prompt
    assert "data_source_unavailable" not in agent.system_prompt
    assert "该项查询暂不可用" not in agent.system_prompt
    assert "需要订单号或 SKU 的工具" not in agent.system_prompt


def test_all_agents_require_simplified_chinese(docs) -> None:
    tool_agent = presale_mod.PresaleAgent(faq=docs["presale"], tools=ToolRegistry([]))
    plain_agent = return_mod.ReturnExchangeAgent(faq=docs["return"])

    for prompt in (tool_agent.system_prompt, plain_agent.system_prompt):
        assert "回答一律使用简体中文" in prompt
        assert "不得中英混杂" in prompt
        assert "不要使用 soon、okay、please" in prompt


def test_tool_agent_prompt_includes_data_source_rule(docs) -> None:
    agent = presale_mod.PresaleAgent(faq=docs["presale"], tools=ToolRegistry([]))

    assert "data_source_unavailable" in agent.system_prompt
    assert "该项查询暂不可用" not in agent.system_prompt


def test_tool_agent_prompt_requires_user_provided_identifier(docs) -> None:
    agent = presale_mod.PresaleAgent(faq=docs["presale"], tools=ToolRegistry([]))
    prompt = agent.system_prompt

    assert "用户已明确提供的值" in prompt
    assert "必须先追问" in prompt
    assert "禁止调用工具" in prompt
    assert "禁止自行生成、猜测或补全标识" in prompt


class ScriptedLLM:
    def __init__(self, tool_calls: list[ToolCall]) -> None:
        self.tool_calls = tool_calls
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> ChatResult:
        self._validate_tool_history(messages)
        self.calls.append(messages)
        if len(self.calls) == 1:
            return ChatResult(content="", tool_calls=self.tool_calls)
        return ChatResult(content="已按兜底章节回答")

    @staticmethod
    def _validate_tool_history(messages: list[dict]) -> None:
        pending: set[str] = set()
        for message in messages:
            role = message.get("role")
            if role == "assistant" and message.get("tool_calls"):
                pending = {call["id"] for call in message["tool_calls"]}
            elif role == "tool":
                pending.discard(message["tool_call_id"])
            elif role in {"user", "assistant"} and pending:
                raise AssertionError(f"tool_calls 缺少 tool 响应：{sorted(pending)}")


class FailingTools:
    def __init__(self, fail_name: str) -> None:
        self.fail_name = fail_name

    def schemas(self) -> list[dict]:
        return []

    def execute(self, name: str, arguments: dict) -> dict:
        if name == self.fail_name:
            return {"error": "data_source_unavailable"}
        return {"ok": True, "tool": name}


def _tool_calls() -> list[ToolCall]:
    return [
        ToolCall(id="call-1", name="check_inventory", arguments={"sku": "SKU-1001"}),
        ToolCall(id="call-2", name="check_restock", arguments={"sku": "SKU-1001"}),
    ]


def test_tool_failure_adds_tool_response_for_every_pending_call(docs) -> None:
    agent = presale_mod.PresaleAgent(
        faq=docs["presale"],
        llm=ScriptedLLM(_tool_calls()),
        tools=FailingTools(fail_name="check_inventory"),
    )

    reply = agent.answer("SKU-1001 有货吗", [])

    tool_messages = [message for message in reply.messages if message["role"] == "tool"]
    assert [message["tool_call_id"] for message in tool_messages] == ["call-1", "call-2"]
    assert reply.source == "faq_fallback"
    assert reply.messages[-1]["role"] == "assistant"


def test_later_tool_failure_keeps_earlier_tool_result(docs) -> None:
    agent = presale_mod.PresaleAgent(
        faq=docs["presale"],
        llm=ScriptedLLM(_tool_calls()),
        tools=FailingTools(fail_name="check_restock"),
    )

    reply = agent.answer("SKU-1001 有货吗", [])

    tool_messages = [message for message in reply.messages if message["role"] == "tool"]
    assert [message["tool_call_id"] for message in tool_messages] == ["call-1", "call-2"]
    assert '"ok": true' in tool_messages[0]["content"]
    assert "data_source_unavailable" in tool_messages[1]["content"]


def test_tool_failure_history_is_valid_for_next_turn(docs) -> None:
    llm = ScriptedLLM(_tool_calls())
    agent = presale_mod.PresaleAgent(
        faq=docs["presale"],
        llm=llm,
        tools=FailingTools(fail_name="check_inventory"),
    )

    first = agent.answer("SKU-1001 有货吗", [])
    second = agent.answer("还有别的颜色吗", first.messages)

    assert second.text == "已按兜底章节回答"
    assert len(llm.calls) == 2


def test_agent_and_client_share_chat_result_model() -> None:
    assert base_mod.ChatResult is ChatResult


def test_registry_covers_every_intent(faq_dir: Path) -> None:
    registry = build_registry(faq_dir)

    for intent in INTENT_NAMES:
        assert registry.get(intent).intent == intent


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
