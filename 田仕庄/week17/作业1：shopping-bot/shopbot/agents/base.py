"""Agent 基类：FAQ 注入、工具失败兜底与工具循环。"""

from __future__ import annotations

import json
import re
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from shopbot.clients.llm_client import ChatResult
from shopbot.config.schema import Intent
from shopbot.utils.faq_loader import FaqDocument


class SupportsChat(Protocol):
    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> ChatResult: ...


class SupportsTools(Protocol):
    def schemas(self) -> list[dict]: ...

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class AgentReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    source: Literal["agent", "faq_fallback", "unknown"] = "agent"
    messages: list[dict] = Field(default_factory=list)


class BaseAgent:
    intent: Intent
    description: str

    def __init__(
        self,
        faq: FaqDocument,
        llm: SupportsChat | None = None,
        tools: SupportsTools | None = None,
        max_tool_rounds: int = 5,
    ) -> None:
        self.faq = faq
        self.llm = llm
        self.tools = tools
        self.max_tool_rounds = max_tool_rounds

    @property
    def tool_fallback(self) -> dict[str, str]:
        return self.faq.tool_fallback

    @property
    def system_prompt(self) -> str:
        parts = [
            f"你是电商客服的{self.description}",
            "回答一律使用简体中文，不得中英混杂；商品型号、SKU、订单号、品牌名等"
            "专有名词可保留原文。不要使用 soon、okay、please 这类英文填充词，"
            "必须用中文表达。",
        ]
        if self.tools is not None:
            parts.append(
                "仅在工具返回 {\"error\": \"data_source_unavailable\"} 时，"
                "才用映射章节回答并说明数据源暂不可用，不得编造查询结果；"
                "其他情况不要提及数据源异常。"
            )
            parts.append(
                "需要订单号或 SKU 的工具只能查询用户已明确提供的值；"
                "本轮输入与历史都没有该值时，必须先追问，"
                "禁止调用工具，也禁止自行生成、猜测或补全标识。"
            )
        parts.append(f"以下是静态 FAQ：\n{self.faq.body}")
        return "\n".join(parts)

    def fallback_answer(self, tool_name: str) -> str:
        section_id = self.faq.tool_fallback.get(tool_name)
        if section_id is None:
            raise KeyError(f"{tool_name} 没有配置兜底章节")
        title = self.faq.sections[section_id]
        return f"该项查询暂不可用。{title}：\n{self._section_text(section_id)}"

    def answer(self, user_input: str, history: list[dict] | None = None) -> AgentReply:
        if self.llm is None:
            raise RuntimeError("Agent 未注入 LLM，无法生成回复")

        turn_messages: list[dict] = [{"role": "user", "content": user_input}]
        messages: list[dict] = [{"role": "system", "content": self.system_prompt}]
        messages.extend(history or [])
        messages.extend(turn_messages)

        if self.tools is None:
            result = self.llm.chat(messages)
            turn_messages.append({"role": "assistant", "content": result.content})
            return AgentReply(text=result.content, source="agent", messages=turn_messages)

        schemas = self.tools.schemas()
        for _ in range(self.max_tool_rounds):
            result = self.llm.chat(messages, tools=schemas)
            if not result.tool_calls:
                turn_messages.append({"role": "assistant", "content": result.content})
                return AgentReply(text=result.content, source="agent", messages=turn_messages)

            assistant_message = {
                "role": "assistant",
                "content": result.content or None,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments, ensure_ascii=False),
                        },
                    }
                    for call in result.tool_calls
                ],
            }
            messages.append(assistant_message)
            turn_messages.append(assistant_message)

            for index, call in enumerate(result.tool_calls):
                try:
                    outcome = self.tools.execute(call.name, call.arguments)
                except Exception:
                    outcome = {"error": "data_source_unavailable"}
                if outcome.get("error") == "data_source_unavailable":
                    # 每个 tool_call_id 都必须有 tool 响应，否则下一轮历史会被拒
                    for pending in result.tool_calls[index:]:
                        tool_message = {
                            "role": "tool",
                            "tool_call_id": pending.id,
                            "content": json.dumps(
                                {"error": "data_source_unavailable"}, ensure_ascii=False
                            ),
                        }
                        messages.append(tool_message)
                        turn_messages.append(tool_message)
                    text = self.fallback_answer(call.name)
                    turn_messages.append({"role": "assistant", "content": text})
                    return AgentReply(text=text, source="faq_fallback", messages=turn_messages)
                tool_message = {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(outcome, ensure_ascii=False),
                }
                messages.append(tool_message)
                turn_messages.append(tool_message)

        messages.append(
            {
                "role": "system",
                "content": "已达到工具调用上限，请用已有信息作答，并说明查询未完成。",
            }
        )
        final = self.llm.chat(messages)
        text = final.content or "这次查询没有完成，请稍后再试。"
        turn_messages.append({"role": "assistant", "content": text})
        return AgentReply(text=text, source="agent", messages=turn_messages)

    def _section_text(self, section_id: str) -> str:
        pattern = re.compile(
            rf"^## {re.escape(section_id)}\s*$\n(.*?)(?=^## \S|\Z)", re.M | re.S
        )
        match = pattern.search(self.faq.body)
        return match.group(1).strip() if match else ""


def main() -> None:
    print("BaseAgent(faq, llm, tools, max_tool_rounds).answer(user_input, history)")


if __name__ == "__main__":
    main()
