"""Interview evaluation report data models."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel
from .jev import JEVResult


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class InterviewQuestionResult(BaseModel):
    question_id: str = ""
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None


class EvidenceReference(BaseModel):
    """模型只能引用输入中的记录 ID 与连续原文片段。"""
    transcript_id: str = Field(max_length=100)
    quote: str = Field(min_length=1, max_length=6000)


class CoveredPoint(BaseModel):
    point_index: int = Field(ge=0, le=29)
    evidence: list[EvidenceReference] = Field(min_length=1, max_length=20)


class QuestionReview(BaseModel):
    question_id: str = Field(max_length=100)
    asked_refs: list[EvidenceReference] = Field(max_length=30)
    answer_refs: list[EvidenceReference] = Field(max_length=50)
    covered_points: list[CoveredPoint] = Field(max_length=30)


class AnswerReviewOutput(BaseModel):
    """只生成证据关联；JEV 分数和状态没有可写字段。"""
    questions: list[QuestionReview] = Field(max_length=20)


class CoachFact(EvidenceReference):
    source: Literal["transcript", "resume"]


class CoachStrength(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    evidence: list[CoachFact] = Field(min_length=1, max_length=10)


class CoachPart(BaseModel):
    section: Literal["背景", "任务", "行动", "结果", "反思"]
    facts: list[CoachFact] = Field(max_length=10)
    missing: list[str] = Field(max_length=10)


class CoachAnswer(BaseModel):
    question_id: str = Field(max_length=100)
    parts: list[CoachPart] = Field(min_length=1, max_length=5)


class InterviewCoachOutput(BaseModel):
    """示例按结构组织引用和待补充项，禁止模型自由编造候选人事实。"""
    strengths: list[CoachStrength] = Field(max_length=10)
    improvements: list[str] = Field(max_length=10)
    practice_focus: list[str] = Field(max_length=10)
    answers: list[CoachAnswer] = Field(max_length=20)


class InterviewEvaluationReport(FlexibleModel):
    assessment_scope: str = "full"
    scoring_version: str = ""
    comparison_context: dict[str, Any] = Field(default_factory=dict)
    revision: int = 0
    stages: dict[str, str] = Field(default_factory=dict)
    input_fingerprint: str = ""
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)

