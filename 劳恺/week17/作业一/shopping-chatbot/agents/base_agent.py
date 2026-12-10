import os
from openai import AsyncOpenAI

class BaseAgent:
    def __init__(self, name: str, system_prompt: str):
        self.name = name
        self.system_prompt = system_prompt
        self.client = AsyncOpenAI(
            api_key=os.getenv("QWEN_API_KEY"),
            base_url=os.getenv("QWEN_CHAT_BASE_URL", "https://maas.qianwenaiapi.com/compatible-mode/v1")
        )
        self.model = os.getenv("CHAT_MODEL", "qwen-plus")

    async def reply(self, user_message: str) -> str:
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_message}
            ],
            temperature=0.4
        )
        return response.choices[0].message.content or "抱歉，我暂时无法生成回答。"
