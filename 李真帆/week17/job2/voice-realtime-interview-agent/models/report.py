"""Interview evaluation report data models."""
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

from .common import FlexibleModel
from .jev import JEVResult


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
    jev: Optional[JEVResult] = None


class TurnScoreResult(BaseModel):
    """逐轮打分模型的结构化输出：题目归属、是否计分、分数与一句点评。"""
    question_index: Optional[int] = None
    scoreable: bool = True
    score: Optional[Union[int, float]] = None
    comment: str = ""

    @field_validator("score")
    @classmethod
    def clamp_score(cls, value):
        if value is None:
            return None
        return max(0.0, min(100.0, float(value)))

    @field_validator("question_index")
    @classmethod
    def validate_question_index(cls, value):
        if value is not None and value < 1:
            return None
        return value


class TurnScoreRecord(FlexibleModel):
    """一轮用户回答的打分归档记录，同时用于实时推送与历史展示。"""
    ts: Optional[str] = None
    item_id: Optional[str] = None
    turn_index: int = 0
    answer: str = ""
    question_index: Optional[int] = None
    status: Literal["scored", "not_answer", "failed"] = "scored"
    score: Optional[Union[int, float]] = None
    comment: str = ""


class QuestionAdvice(BaseModel):
    """单道题的改进建议。"""
    question: str = ""
    advice: str = ""


class AdviceReport(BaseModel):
    """面试建议 Agent 的结构化输出，面向候选人的可执行建议。"""
    overall_comment: str = ""
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    per_question: list[QuestionAdvice] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)

