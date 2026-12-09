"""In-interview periodic scoring records and report trend points."""
from typing import Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel

ScoreValue = Union[int, float]


class LiveScoreRecord(FlexibleModel):
    """一次过程分结果：只反映截至该时刻已出现的对话证据。"""
    ts: str = ""
    elapsed_seconds: float = 0.0
    turn_count: int = 0
    scores: dict[str, ScoreValue] = Field(default_factory=dict)
    confidences: dict[str, float] = Field(default_factory=dict)
    overall: Optional[ScoreValue] = None
    average: Optional[ScoreValue] = None
    model: Optional[str] = None
    request_id: Optional[str] = None
    latency_ms: Optional[ScoreValue] = None
    error: str = ""


class LiveTrendPoint(BaseModel):
    """面试报告中展示的一条过程分趋势点。"""
    elapsed_seconds: float = 0.0
    ts: str = ""
    average: Optional[ScoreValue] = None
    overall: Optional[ScoreValue] = None
    scores: dict[str, ScoreValue] = Field(default_factory=dict)
