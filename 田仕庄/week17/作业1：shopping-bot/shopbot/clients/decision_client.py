"""决策模型客户端：dashscope client.decision，只负责调用与响应解析，不做路由判定。"""

from __future__ import annotations

import time
from collections.abc import Mapping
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

QUESTIONS: dict[str, Any] = {
    "is_shopping": {
        "type": "noul",
        "instructions": "用户这句话是否在咨询、购买、使用、维修或退换某件商品，或查询该商品的订单/物流/售后？",
        "criteria": {
            "true": "涉及具体商品或订单的售前咨询、故障排查、保修售后、物流查询（含发货地、配送时效）、退换货，包括商品功能或异常的使用求助",
            "false": "与具体商品和订单无关的通用知识、编程、天气、新闻、闲聊等",
        },
    },
    "intent_type": {
        "type": "choice",
        "instructions": "该购物问题的首要意图是什么？",
        "criteria": {
            "presale": "商品推荐、参数、库存与补货",
            "aftersale": "订单付款/发货状态、商品故障排查、保修、售后工单",
            "logistics": "包裹轨迹、派送进度、发货地与配送时效；问包裹走到哪一步或何时送达归此类",
            "return": "退换货规则与流程",
        },
    },
}


class IsShoppingAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    noul: float


class IntentAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    choice: str
    confidence: float
    probabilities: dict[str, float] = Field(default_factory=dict)


class DecisionAnswers(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_shopping: IsShoppingAnswer | None = None
    intent_type: IntentAnswer | None = None


class Usage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    input_tokens: int = 0


class DecisionResponse(BaseModel):
    # 响应可能随服务端演进新增字段，解析时忽略未知项
    model_config = ConfigDict(extra="ignore")

    request_id: str | None = None
    model: str = "decision-model"
    answers: DecisionAnswers
    usage: Usage = Field(default_factory=Usage)
    latency_ms: float = 0.0


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return dict(model_dump())
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return {key: item for key, item in vars(value).items() if not key.startswith("_")}


def _is_retryable(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code == "REQUEST_TIMEOUT":
        return True
    if isinstance(code, int) and 500 <= code < 600:
        return True
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and 500 <= status < 600:
        return True
    return "timeout" in type(exc).__name__.lower() or "timeout" in str(exc).lower()


class DecisionClient:
    def __init__(
        self,
        api_key: str,
        workspace_id: str,
        region: str,
        model: str = "decision-model",
        timeout_s: float = 15.0,
        max_retries: int = 1,
    ) -> None:
        self.api_key = api_key
        self.workspace_id = workspace_id
        self.region = region
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._client: Any | None = None

    def warmup(self) -> None:
        """建立 TLS 连接并触发模型冷启动；不写业务日志、不计入轮次。"""
        self._call_once({"history": [], "user_input": "预热"}, self.timeout_s)

    def decide(self, user_input: str, history: list[dict] | None = None) -> DecisionResponse:
        state = {
            "history": [
                f"{message.get('role')}: {message.get('content')}"
                for message in (history or [])
                if message.get("content")
            ],
            "user_input": user_input,
        }
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            call_id = new_call_id()
            started = time.perf_counter()
            try:
                timeout = request_timeout(self.timeout_s, "decision", call_id, attempt + 1)
                response = self._call_once(state, timeout)
            except TurnBudgetExceeded:
                raise
            except Exception as exc:
                last_exc = exc
                retryable = _is_retryable(exc)
                log_error(
                    "decision",
                    exc,
                    call_id=call_id,
                    attempt=attempt + 1,
                    retryable=retryable,
                    request_id=request_id_of(exc),
                )
                if attempt >= self.max_retries or not retryable:
                    raise
                turn = current_turn()
                delay = min(1.0, max(0.0, turn.remaining())) if turn is not None else 1.0
                time.sleep(delay)
                continue

            turn = current_turn()
            if turn is not None:
                turn.add_tokens(response.usage.input_tokens)
            log_info(
                "decision_call",
                call_id=call_id,
                request_id=response.request_id,
                stage="decision",
                model=response.model,
                attempt=attempt + 1,
                latency_ms=round((time.perf_counter() - started) * 1000, 1),
                input_tokens=response.usage.input_tokens,
            )
            return response
        assert last_exc is not None
        raise last_exc

    def _get_client(self) -> Any:
        if self._client is None:
            from dashscope import Client

            self._client = Client(
                api_key=self.api_key,
                workspace=self.workspace_id,
                region=self.region,
            )
        return self._client

    def _call_once(self, state: dict[str, Any], timeout_s: float) -> DecisionResponse:
        client = self._get_client()
        result = client.decision.create(
            model=self.model,
            state=state,
            questions=QUESTIONS,
            timeout=timeout_s,
        )
        if hasattr(result, "status_code") and result.status_code and result.status_code >= 400:
            raise RuntimeError(f"decision-model 调用失败：HTTP {result.status_code}")
        return DecisionResponse.model_validate(_as_mapping(result))


def main() -> None:
    sample = DecisionResponse.model_validate(
        {
            "request_id": "req-demo",
            "model": "decision-model",
            "answers": {
                "is_shopping": {"noul": 0.96},
                "intent_type": {
                    "choice": "presale",
                    "confidence": 0.91,
                    "probabilities": {"presale": 0.94},
                },
            },
            "usage": {"input_tokens": 800},
            "latency_ms": 620.0,
        }
    )
    print(sample.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
