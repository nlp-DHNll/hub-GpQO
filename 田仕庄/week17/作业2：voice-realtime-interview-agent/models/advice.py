"""Post-interview coaching advice models."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .common import FlexibleModel


class AdviceImprovement(BaseModel):
    """一条跨题归纳的改进建议。"""
    dimension: str = Field(description="能力维度，取给定五维之一")
    issue: str = Field(description="具体问题，需指向实际表现")
    action: str = Field(description="可执行的改进动作")
    example: str = Field(default="", description="一句示范，可为空")


class QuestionAdvice(BaseModel):
    """单道题的诊断与参考改写；状态与分数由系统回填。"""
    index: int = Field(description="题目序号，必须与给定题号一致")
    question: str = Field(default="", description="原样回填题目")
    diagnosis: str = Field(description="2-3 句，指出这次回答卡在哪里")
    missing_points: list[str] = Field(default_factory=list, description="本次未覆盖的关键信息")
    suggested_answer: str = Field(default="", description="第一人称口语改写，120-250 字")
    improvement: str = Field(default="", description="下一次最该改的一个动作")


class AdviceAction(BaseModel):
    """行动计划中的一步。"""
    priority: Literal["high", "medium", "low"] = "medium"
    title: str
    detail: str
    practice: str = Field(default="", description="可执行的练习方式")


class AdviceDraft(BaseModel):
    """语言模型的结构化输出，不含任何系统元数据。"""
    summary: str = Field(description="120-200 字总评")
    strengths: list[str] = Field(default_factory=list, description="2-4 条有证据的亮点")
    improvements: list[AdviceImprovement] = Field(default_factory=list, description="3-5 条跨题建议")
    question_advices: list[QuestionAdvice] = Field(default_factory=list, description="每道预设题一条")
    action_plan: list[AdviceAction] = Field(default_factory=list, description="2-4 条按优先级排序")
    evidence_notes: list[str] = Field(default_factory=list, description="引用到的关键证据短句")


class InterviewAdvice(FlexibleModel):
    """归档到 advice.json 并返回前端的建议结果。"""
    available: bool = True
    model: Optional[str] = None
    generated_at: str = ""
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    improvements: list[AdviceImprovement] = Field(default_factory=list)
    question_advices: list[QuestionAdvice] = Field(default_factory=list)
    action_plan: list[AdviceAction] = Field(default_factory=list)
    evidence_notes: list[str] = Field(default_factory=list)
    disclaimer: str = ""
    error: str = ""

    @classmethod
    def from_draft(
        cls,
        draft: AdviceDraft,
        *,
        model: str = "",
        generated_at: str = "",
        disclaimer: str = "",
    ) -> "InterviewAdvice":
        """把模型输出与系统元数据合并成可归档结果。"""
        return cls(
            **draft.model_dump(mode="python"),
            model=model or None,
            generated_at=generated_at,
            disclaimer=disclaimer,
        )


__all__ = [
    "AdviceAction",
    "AdviceDraft",
    "AdviceImprovement",
    "InterviewAdvice",
    "QuestionAdvice",
]
