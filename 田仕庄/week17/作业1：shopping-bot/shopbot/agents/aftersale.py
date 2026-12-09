"""售后 Agent：订单状态、故障排查、保修与工单。"""

from __future__ import annotations

from pathlib import Path

from shopbot.agents.base import BaseAgent
from shopbot.config.schema import Intent


class AftersaleAgent(BaseAgent):
    intent: Intent = "aftersale"
    description = "售后助手，负责订单状态、故障排查、保修与工单"


def main() -> None:
    from shopbot.utils.faq_loader import load_all

    faq_dir = Path(__file__).resolve().parents[2] / "resources" / "faq"
    agent = AftersaleAgent(load_all(faq_dir)["aftersale"])
    print(agent.system_prompt[:160])


if __name__ == "__main__":
    main()
