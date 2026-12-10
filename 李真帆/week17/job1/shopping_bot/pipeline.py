from __future__ import annotations

from dataclasses import dataclass

from shopping_bot.agents import AGENTS, AgentError
from shopping_bot.decision import DecisionError, decide
from shopping_bot.router import route

SERVICE_ERROR_REPLY = "服务暂时不可用，请稍后再试。"


@dataclass
class Turn:
    content: str
    tag: str
    trace: str
    tone: str  # green / gray / red


def handle_turn(question: str, history: list[dict] | None = None) -> Turn:
    try:
        decision = decide(question, history)
    except DecisionError:
        return Turn(SERVICE_ERROR_REPLY, "失败", "决策服务不可用", "red")
    result = route(decision)
    if result.action != "agent":
        return Turn(result.reply, result.tag, result.trace, "gray")
    try:
        reply = AGENTS[result.agent].reply(question, history)
    except AgentError:
        return Turn(SERVICE_ERROR_REPLY, "失败", result.trace, "red")
    return Turn(reply, result.tag, result.trace, "green")
