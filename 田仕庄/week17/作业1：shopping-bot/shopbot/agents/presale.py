"""售前 Agent：商品推荐、参数解读、库存与补货。"""

from __future__ import annotations

from pathlib import Path

from shopbot.agents.base import BaseAgent
from shopbot.config.schema import Intent


class PresaleAgent(BaseAgent):
    intent: Intent = "presale"
    description = "售前导购助手，负责商品推荐、参数解读与库存补货咨询"


def main() -> None:
    from shopbot.utils.faq_loader import load_all

    faq_dir = Path(__file__).resolve().parents[2] / "resources" / "faq"
    agent = PresaleAgent(load_all(faq_dir)["presale"])
    print(agent.system_prompt[:160])


if __name__ == "__main__":
    main()
