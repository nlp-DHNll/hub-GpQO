"""初始化共享对话模型，读取各角色独立的提示词和演示资料。"""

import json
from pathlib import Path

from langchain_deepseek import ChatDeepSeek


ROOT = Path(__file__).resolve().parent


def build_model(config):
    """显式传入官方服务配置，失败时由用户决定是否再次发送。"""
    return ChatDeepSeek(model=config["DEEPSEEK_MODEL"], api_key=config["DEEPSEEK_API_KEY"],
                        base_url=config["DEEPSEEK_BASE_URL"], timeout=60, max_retries=0)


def read_prompt(role, facts=None):
    """固定资料随角色提示传入；整张订单表不会提供给模型。"""
    prompt = (ROOT / "prompts" / f"{role}.md").read_text(encoding="utf-8").strip()
    if facts is not None:
        prompt += "\n演示资料：" + json.dumps(facts, ensure_ascii=False)
    return prompt
