"""qwen-flash 客户端：openai SDK 调 DashScope 兼容端点，SDK 自动重试关闭。"""

from __future__ import annotations

import json
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shopbot.utils.log import (
    TurnBudgetExceeded,
    current_turn,
    log_error,
    log_info,
    new_call_id,
    request_id_of,
    request_timeout,
)

DASHSCOPE_COMPAT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def _is_retryable_llm(exc: BaseException) -> bool:
    for value in (getattr(exc, "status_code", None), getattr(exc, "code", None)):
        if isinstance(value, int) and (value == 429 or 500 <= value < 600):
            return True
    name = type(exc).__name__.lower()
    return any(marker in name for marker in ("timeout", "connection", "ratelimit"))


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    input_tokens: int = 0


class LLMClient:
    def __init__(
        self,
        api_key: str,
        model: str = "qwen-flash",
        timeout_s: float = 30.0,
        max_retries: int = 1,
        base_url: str = DASHSCOPE_COMPAT_BASE_URL,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.base_url = base_url
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout_s,
                max_retries=0,
            )
        return self._client

    def warmup(self) -> None:
        """只发最小请求预热连接与模型，不写业务日志、不计 token。"""
        self._get_client().chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": "只回复 OK"}],
            temperature=0,
            max_tokens=1,
            timeout=self.timeout_s,
        )

    def complete(self, messages: list[dict]) -> str:
        return self.chat(messages).content

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> ChatResult:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            call_id = new_call_id()
            started = time.perf_counter()
            try:
                timeout = request_timeout(self.timeout_s, "llm", call_id, attempt + 1)
                client = self._get_client()
                kwargs: dict[str, Any] = {}
                if tools:
                    kwargs["tools"] = tools
                response = client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=0,
                    timeout=timeout,
                    **kwargs,
                )
                message = response.choices[0].message
                tool_calls = [
                    ToolCall(
                        id=call.id,
                        name=call.function.name,
                        arguments=self._parse_arguments(call.function.arguments),
                    )
                    for call in (message.tool_calls or [])
                ]
                usage = response.usage
                result = ChatResult(
                    content=message.content or "",
                    tool_calls=tool_calls,
                    input_tokens=usage.prompt_tokens if usage else 0,
                )
            except TurnBudgetExceeded:
                raise
            except Exception as exc:
                last_exc = exc
                retryable = _is_retryable_llm(exc)
                will_retry = retryable and attempt < self.max_retries
                log_error(
                    "llm",
                    exc,
                    call_id=call_id,
                    attempt=attempt + 1,
                    retryable=will_retry,
                    request_id=request_id_of(exc),
                )
                if not will_retry:
                    raise
                turn = current_turn()
                delay = min(0.5, max(0.0, turn.remaining())) if turn is not None else 0.5
                time.sleep(delay)
                continue

            turn = current_turn()
            if turn is not None:
                turn.add_tokens(result.input_tokens)
            log_info(
                "llm_call",
                call_id=call_id,
                request_id=request_id_of(response),
                stage="llm",
                model=self.model,
                tool_call_count=len(result.tool_calls),
                latency_ms=round((time.perf_counter() - started) * 1000, 1),
                input_tokens=result.input_tokens,
                attempt=attempt + 1,
            )
            return result

        assert last_exc is not None
        raise last_exc

    @staticmethod
    def _parse_arguments(raw: str | None) -> dict[str, Any]:
        try:
            value = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}


def main() -> None:
    print(
        "LLMClient(api_key=..., model='qwen-flash').complete(messages)\n"
        f"base_url={DASHSCOPE_COMPAT_BASE_URL}（真实调用需要 DASHSCOPE_API_KEY）"
    )


if __name__ == "__main__":
    main()
