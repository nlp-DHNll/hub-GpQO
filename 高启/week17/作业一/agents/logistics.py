"""物流客服先在本地按单号匹配，再向模型提供一笔配送记录。"""

import re

from langchain.agents import create_agent

from deepseek_client import read_prompt


def build(model):
    return create_agent(model, name="logistics", system_prompt=read_prompt("logistics"))


def lookup(question, history, orders):
    """演示单号为 DEMO 加数字。仅在明确指代上一单时沿用历史单号。"""
    pattern = r"(?<![A-Za-z0-9_-])DEMO[0-9]+(?![A-Za-z0-9_-])"
    matches = re.findall(pattern, question, re.I | re.ASCII)
    if not matches and any(word in question for word in ("这单", "这一单", "刚才那单")):
        for turn in reversed(history):
            matches = re.findall(pattern, turn["问题"], re.I | re.ASCII)
            if matches:
                break
    if len(set(item.upper() for item in matches)) != 1:
        return None, "请提供一个完整的演示订单号（格式为 DEMO 加数字）。"
    order_id = matches[0].upper()
    if order_id not in orders:
        return None, f"查不到订单 {order_id}，请核对单号。"
    return {"单号": order_id, **orders[order_id]}, None
