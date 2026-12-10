"""售后客服处理使用、故障和保修咨询。"""

from langchain.agents import create_agent

from deepseek_client import read_prompt


def build(model, data):
    return create_agent(model, name="aftersales", system_prompt=read_prompt("aftersales", data["support"]))
