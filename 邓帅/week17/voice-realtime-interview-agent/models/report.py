"""Interview evaluation report data models."""
from typing import Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel
from .jev import JEVResult
from .session import LiveScoreRecord


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class InterviewQuestionResult(BaseModel):
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None
    # 以下四项由面试后建议 agent 填充；JEV 不生成文本。
    answer_summary: str = ""
    evidence: str = ""
    missing_points: list[str] = Field(default_factory=list)
    advice: str = ""


class QuestionAdvice(BaseModel):
    """建议 agent 对单道题的复盘：概括回答、引用证据、指出缺口、给出改法。"""
    index: int = Field(description="题目序号，从 1 开始，与输入清单一致")
    answer_summary: str = Field(default="", description="用一句话概括候选人对该题的实际回答；未作答则说明未作答")
    evidence: str = Field(default="", description="转写中最能代表回答质量的一句原话引用，不得改写或编造；无则留空")
    missing_points: list[str] = Field(default_factory=list, description="对照参考要点，回答中缺失或说得不够具体的关键点，每条一句")
    advice: str = Field(default="", description="一到两句具体可执行的改进建议，说明怎样答得更好")


class InterviewAdvice(BaseModel):
    """面试后建议 agent 的结构化输出，面向候选人复盘。"""
    summary: str = Field(default="", description="两到三句总体评价：结合岗位要求概括本次表现，语气专业友善")
    strengths: list[str] = Field(default_factory=list, description="2 到 4 条表现亮点，每条引用转写中的具体事实")
    improvements: list[str] = Field(default_factory=list, description="2 到 4 条最值得优先改进的地方，每条具体可执行")
    recommendation: str = Field(default="", description="一段练习建议：下次面试前应重点准备什么、如何练")
    questions: list[QuestionAdvice] = Field(default_factory=list, description="逐题复盘；未提问的题可以跳过")


class InterviewEvaluationReport(FlexibleModel):
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None
    # 面试后建议 agent 的输出已合并到以下字段；生成失败时记录原因，不影响 JEV 评分。
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    recommendation: str = ""
    advice_model: Optional[str] = None
    advice_error: Optional[str] = None
    # 面试进行中的实时评分快照，在返回报告时从归档附带。
    live_scores: list[LiveScoreRecord] = Field(default_factory=list)

