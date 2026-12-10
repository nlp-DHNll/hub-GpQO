"""JEV（千问AI平台决策模型）客户端：一次前向回答“是否购物相关 + 四分类”。"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request

from pydantic import ValidationError

from schemas import CATEGORY_OPTIONS, JEVError, RoutingDecision

IS_SHOPPING_QUESTION = (
    "用户的问题是否与购物相关？购物相关指：购买前的商品咨询、下单后的售后支持、"
    "物流配送、退换货。闲聊、写作、编程、天气、新闻等与购物无关的问题算不相关。"
)
CATEGORY_QUESTION = "若与购物相关，用户的问题属于哪一类？按问题的主要意图判断。"
CATEGORY_CRITERIA = {
    "presale": "售前：商品推荐、参数对比、价格优惠、下单前的咨询",
    "aftersale": "售后：商品质量问题、使用故障、维修、投诉",
    "logistics": "物流：发货进度、快递到哪了、配送时间、收货",
    "return_exchange": "退换货：退货、换货、退款进度与政策",
    "other": "其他或无法判断",
}


class _RetryableError(RuntimeError):
    """网络错误、超时或 5xx：值得重试一次。"""


def build_questions() -> dict[str, dict]:
    """一次 JEV 请求携带的两个 typed 问题。"""
    return {
        "is_shopping": {"type": "noul", "instructions": IS_SHOPPING_QUESTION},
        "category": {
            "type": "choice",
            "instructions": CATEGORY_QUESTION,
            "criteria": CATEGORY_CRITERIA,
        },
    }


def parse_response(payload: dict) -> RoutingDecision:
    """把 /systemone 的响应解析成 RoutingDecision；不合约定的响应抛 JEVError。"""
    try:
        answers = payload["answers"]
        decision = RoutingDecision(
            is_shopping=float(answers["is_shopping"]["noul"]),
            category=str(answers["category"]["choice"]),
            confidence=float(answers["category"]["confidence"]),
            probabilities={
                key: float(value) for key, value in answers["category"]["probabilities"].items()
            },
            latency_ms=float(payload.get("latency_ms", 0.0)),
            input_tokens=int((payload.get("usage") or {}).get("input_tokens", 0)),
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise JEVError(f"JEV 响应不合约定的格式：{payload!r}") from exc
    if decision.category not in CATEGORY_OPTIONS:
        raise JEVError(f"JEV 返回了未知类别：{decision.category!r}")
    return decision


class JEVClient:
    """同步 urllib 客户端；网络错误 / 超时 / 5xx 重试一次，4xx 不重试。"""

    def __init__(
        self,
        *,
        api_key: str,
        url: str,
        model: str,
        timeout: float = 10.0,
        retries: int = 1,
    ):
        self.api_key = api_key
        self.url = url
        self.model = model
        self.timeout = timeout
        self.retries = retries

    def decide(self, question: str) -> RoutingDecision:
        if not self.api_key:
            raise JEVError("缺少 JEV 密钥（DASHSCOPE_API_KEY，或回退的 API_KEY）")
        body = json.dumps(
            {
                "model": self.model,
                "state": {"user_question": question},
                "questions": build_questions(),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        last_error: _RetryableError | None = None
        for _ in range(self.retries + 1):
            try:
                return self._post(body)
            except _RetryableError as exc:
                last_error = exc
        raise JEVError(f"JEV 请求失败（已重试 {self.retries} 次）：{last_error}") from last_error

    def _post(self, body: bytes) -> RoutingDecision:
        request = urllib.request.Request(
            self.url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(500).decode("utf-8", errors="replace")
            if exc.code >= 500:
                raise _RetryableError(f"HTTP {exc.code}：{detail}") from exc
            raise JEVError(f"JEV 请求失败（HTTP {exc.code}）：{detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            raise _RetryableError(f"网络错误：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise JEVError("JEV 返回的不是 JSON") from exc
        return parse_response(payload)
