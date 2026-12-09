"""Qwen 对话客户端（OpenAI 兼容协议，纯标准库实现，无需安装 openai SDK）。

只做"生成自然语言"这一件事：路由、打分交给 Jev，写话交给 Qwen。
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from typing import Any, Iterable

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen-plus"


class QwenError(RuntimeError):
    pass


class QwenClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
        max_retries: int = 3,
    ) -> None:
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
        self.base_url = (base_url or os.getenv("QWEN_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.getenv("QWEN_MODEL") or DEFAULT_MODEL
        self.timeout = timeout
        self.max_retries = max_retries

    def chat(
        self,
        messages: Iterable[dict[str, Any]],
        temperature: float = 0.3,
        max_tokens: int = 1500,
        model: str | None = None,
    ) -> str:
        if not self.api_key:
            raise QwenError("未设置 DASHSCOPE_API_KEY，无法调用 Qwen。")

        payload = {
            "model": model or self.model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"].strip()
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:500]
                last_err = QwenError(f"HTTP {e.code}: {detail}")
                if 400 <= e.code < 500 and e.code != 429:
                    raise last_err from e
            except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as e:
                last_err = QwenError(f"网络或解析异常: {e}")
            time.sleep(min(2**attempt * 0.8, 5) + random.uniform(0, 0.4))

        raise last_err or QwenError("Qwen 调用失败")