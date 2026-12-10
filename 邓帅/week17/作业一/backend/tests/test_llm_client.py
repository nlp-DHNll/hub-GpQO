"""LLMClient：只取 delta.content，忽略 reasoning_content 与空块；OpenAI 客户端用桩替换。"""

import asyncio
from types import SimpleNamespace

from llm_client import LLMClient
from schemas import AgentSpec

SPEC = AgentSpec(key="logistics", name="物流客服 Agent", instructions="你是物流客服。")


def chunk(content=None, reasoning=None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(delta=SimpleNamespace(content=content, reasoning_content=reasoning))
        ]
    )


class StubCompletions:
    def __init__(self, chunks):
        self._chunks = chunks
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)

        async def gen():
            for item in self._chunks:
                yield item

        return gen()


def make_client(chunks):
    stub = SimpleNamespace(chat=SimpleNamespace(completions=StubCompletions(chunks)))
    client = LLMClient(
        api_key="k", base_url="https://llm.example/v1", model="test-model", client=stub
    )
    return client, stub.chat.completions


def collect(agen):
    async def run():
        return [piece async for piece in agen]

    return asyncio.run(run())


def test_stream_reply_yields_only_content() -> None:
    client, completions = make_client(
        [
            chunk(content=None, reasoning="先想一想"),
            SimpleNamespace(choices=[]),
            chunk(content="您好"),
            chunk(content="！"),
        ]
    )

    pieces = collect(client.stream_reply(SPEC, "在吗"))

    assert pieces == ["您好", "！"]
    (call,) = completions.calls
    assert call["model"] == "test-model"
    assert call["stream"] is True
    assert call["temperature"] == 0.3
    assert call["max_tokens"] == 800
    assert call["messages"] == [
        {"role": "system", "content": "你是物流客服。"},
        {"role": "user", "content": "在吗"},
    ]
