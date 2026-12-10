"""Interview preparation and question data models."""
from typing import Literal, Union

from pydantic import BaseModel, Field


class MaterialSnapshot(BaseModel):
    """同一版本的正文、原文件来源及人工确认状态。"""
    version: int = 1
    job_description: str = ""
    resume: str = ""
    confirmed: bool = False
    status: str = "pending"
    error: str = ""
    sources: dict[str, list[str]] = Field(default_factory=dict)


class ExtractedMaterial(BaseModel):
    """视觉模型只提取图片中可见文字，不生成经历或评价。"""
    text: str = Field(min_length=1, max_length=60_000)


class InterviewQuestion(BaseModel):
    """单道生成题及其内部考察点、回答覆盖参考项。"""
    id: str = ""
    question: str = Field(min_length=1, max_length=4000)
    category: Literal["technical", "non_technical"]
    focus: str = Field(max_length=4000)
    expected_points: list[str] = Field(max_length=30)


class MatchItem(BaseModel):
    """岗位与简历原文引用；引用真实性由准备服务校验。"""
    requirement: str = Field(max_length=2000)
    job_quote: str = Field(max_length=4000)
    resume_quote: str = Field(default="", max_length=4000)
    pending: str = Field(default="", max_length=2000)
    possible_followup: str = Field(default="", max_length=2000)


class InterviewPlan(BaseModel):
    """供前后端传递的岗位摘要、题目计划和评价维度结构。"""
    role_title: str
    role_summary: str
    questions: list[InterviewQuestion]
    evaluation_criteria: list[str]
    version: int = 0
    match_analysis: list[MatchItem] = Field(default_factory=list, max_length=30)
    match_note: str = ""


class InterviewPreparationRequest(BaseModel):
    job_title: str = ""
    technical_question_count: int = 0
    nontechnical_question_count: int = 0
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    resume_source: str = "pasted text"
    resume_images: list[str] = Field(default_factory=list)
    job_screenshots: list[str] = Field(default_factory=list)


class ArchivedSessionConfig(BaseModel):
    assessment_scope: Literal["full", "single_question"] = "full"
    mode: Literal["simulation", "practice"] = "simulation"
    max_followups: int = Field(default=2, ge=0, le=5)
    plan_version: int = 0
    title: str = "模拟面试"
    questions: list[Union[InterviewQuestion, str]] = Field(default_factory=list)
    evaluation_criteria: str = ""

