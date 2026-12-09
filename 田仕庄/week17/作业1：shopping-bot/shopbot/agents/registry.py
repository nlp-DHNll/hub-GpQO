"""Agent 注册表：意图 → Agent 实例。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shopbot.agents.aftersale import AftersaleAgent
from shopbot.agents.base import BaseAgent, SupportsChat, SupportsTools
from shopbot.agents.logistics import LogisticsAgent
from shopbot.agents.presale import PresaleAgent
from shopbot.agents.return_exchange import ReturnExchangeAgent
from shopbot.config.schema import INTENT_NAMES, Intent
from shopbot.utils.faq_loader import load_all


class AgentRegistry:
    def __init__(self, agents: Mapping[Intent, BaseAgent]) -> None:
        self._agents = dict(agents)

    def get(self, intent: Intent) -> BaseAgent:
        try:
            return self._agents[intent]
        except KeyError as exc:
            raise KeyError(f"未注册的意图：{intent}") from exc


def build_registry(
    faq_dir: Path,
    llm: SupportsChat | None = None,
    tools: Mapping[Intent, SupportsTools] | None = None,
    max_tool_rounds: int = 5,
) -> AgentRegistry:
    docs = load_all(faq_dir)
    tools = tools or {}
    agents: dict[Intent, BaseAgent] = {
        "presale": PresaleAgent(
            docs["presale"], llm=llm, tools=tools.get("presale"), max_tool_rounds=max_tool_rounds
        ),
        "aftersale": AftersaleAgent(
            docs["aftersale"], llm=llm, tools=tools.get("aftersale"), max_tool_rounds=max_tool_rounds
        ),
        "logistics": LogisticsAgent(
            docs["logistics"], llm=llm, tools=tools.get("logistics"), max_tool_rounds=max_tool_rounds
        ),
        "return": ReturnExchangeAgent(
            docs["return"], llm=llm, max_tool_rounds=max_tool_rounds
        ),
    }
    missing = set(INTENT_NAMES) - set(agents)
    if missing:
        raise ValueError(f"未注册意图：{sorted(missing)}")
    return AgentRegistry(agents)


def main() -> None:
    faq_dir = Path(__file__).resolve().parents[2] / "resources" / "faq"
    registry = build_registry(faq_dir)
    for intent in INTENT_NAMES:
        agent = registry.get(intent)
        print(f"{intent}: {type(agent).__name__}, tools={sorted(agent.tool_fallback)}")


if __name__ == "__main__":
    main()
