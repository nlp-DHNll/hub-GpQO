"""退换货客服根据演示政策解释条件与申请步骤。"""

from langchain.agents import create_agent

from deepseek_client import read_prompt


def build(model, data):
    return create_agent(model, name="returns", system_prompt=read_prompt("returns", data["returns"]))
