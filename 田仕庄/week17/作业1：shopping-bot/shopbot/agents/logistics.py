"""物流 Agent：轨迹与时效咨询。"""

from __future__ import annotations

from pathlib import Path

from shopbot.agents.base import BaseAgent
from shopbot.config.schema import Intent


class LogisticsAgent(BaseAgent):
    intent: Intent = "logistics"
    description = "物流助手，负责物流轨迹、时效与异常处理"


def main() -> None:
    from shopbot.utils.faq_loader import load_all

    faq_dir = Path(__file__).resolve().parents[2] / "resources" / "faq"
    agent = LogisticsAgent(load_all(faq_dir)["logistics"])
    print(agent.system_prompt[:160])


if __name__ == "__main__":
    main()
