from agents.presale_agent import PresaleAgent
from agents.aftersales_agent import AftersalesAgent
from agents.logistics_agent import LogisticsAgent
from agents.return_agent import ReturnAgent

class AgentRouter:
    def __init__(self):
        self.agents = {
            "presale": PresaleAgent(),
            "aftersales": AftersalesAgent(),
            "logistics": LogisticsAgent(),
            "return_refund": ReturnAgent()
        }

    async def dispatch(self, category: str, message: str) -> str:
        agent = self.agents.get(category)
        if agent is None:
            return "这个购物问题暂时无法准确分类，请补充更多信息。"
        return await agent.reply(message)
