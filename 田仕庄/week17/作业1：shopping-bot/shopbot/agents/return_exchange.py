"""退换货 Agent：无工具，静态 FAQ 全文注入。"""

from __future__ import annotations

from pathlib import Path

from shopbot.agents.base import BaseAgent
from shopbot.config.schema import Intent


class ReturnExchangeAgent(BaseAgent):
    intent: Intent = "return"
    description = "退换货助手，只解释退换货条件、流程、时限与运费规则"


def main() -> None:
    from shopbot.utils.faq_loader import load_all

    faq_dir = Path(__file__).resolve().parents[2] / "resources" / "faq"
    agent = ReturnExchangeAgent(load_all(faq_dir)["return"])
    print(agent.system_prompt[:160])


if __name__ == "__main__":
    main()
