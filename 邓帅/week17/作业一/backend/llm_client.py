"""Agent 回复客户端：按 AgentSpec 的 instructions 流式生成纯文本回复。"""

from __future__ import annotations

from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from schemas import AgentSpec

TEMPERATURE = 0.3
MAX_TOKENS = 800
OPENAI_TIMEOUT_SECONDS = 60  # 流式请求的总超时；SDK 默认 600 秒，卡住的流会拖住前端


class LLMClient:
    """只取 delta.content； reasoning_content（若有）一律忽略。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        client: AsyncOpenAI | None = None,
    ):
        self._client = client or AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=OPENAI_TIMEOUT_SECONDS
        )
        self.model = model

    async def stream_reply(self, spec: AgentSpec, question: str) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": spec.instructions},
                {"role": "user", "content": question},
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            stream=True,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            content = chunk.choices[0].delta.content
            if content:
                yield content
