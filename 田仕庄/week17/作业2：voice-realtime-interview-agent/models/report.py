"""Interview evaluation report data models."""
from typing import Any, Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel
from .jev import JEVResult
from .live import LiveTrendPoint


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class InterviewQuestionResult(BaseModel):
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    live_trend: list[LiveTrendPoint] = Field(default_factory=list)
    jev: Optional[JEVResult] = None


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

