"""售前客服只使用演示商品资料。"""

from langchain.agents import create_agent

from deepseek_client import read_prompt


def build(model, data):
    return create_agent(model, name="presales", system_prompt=read_prompt("presales", data["product"]))
