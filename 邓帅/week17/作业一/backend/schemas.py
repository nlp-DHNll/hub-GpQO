"""路由判定、Agent 定义、SSE 事件与客户端接口的数据结构。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from pydantic import BaseModel, Field

CATEGORIES = ("presale", "aftersale", "logistics", "return_exchange")
CATEGORY_OPTIONS = (*CATEGORIES, "other")


class JEVError(RuntimeError):
    """JEV 请求在重试后仍失败，或返回了不合约定的响应。"""


class RoutingDecision(BaseModel):
    """一次 JEV 判定：是否购物相关 + 四分类及其置信度、概率分布。"""

    is_shopping: float = Field(ge=0.0, le=1.0)
    category: str
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(default_factory=dict)
    latency_ms: float = 0.0
    input_tokens: int = 0


class AgentSpec(BaseModel):
    """一个类型 Agent 的单独定义：类别键、显示名、system prompt 全文。"""

    key: str
    name: str
    instructions: str

    model_config = {"frozen": True}


class RouteEvent(BaseModel):
    is_shopping: float
    category: str
    confidence: float
    probabilities: dict[str, float]
    latency_ms: float
    input_tokens: int
    target: str


class AgentEvent(BaseModel):
    node: str
    name: str
    category: str


class ErrorEvent(BaseModel):
    message: str


class JEVLike(Protocol):
    """路由图依赖的 JEV 客户端接口（真实与假客户端一致）。"""

    def decide(self, question: str) -> RoutingDecision: ...


class LLMLike(Protocol):
    """路由图依赖的回复客户端接口（真实与假客户端一致）。"""

    def stream_reply(self, spec: AgentSpec, question: str) -> AsyncIterator[str]: ...
