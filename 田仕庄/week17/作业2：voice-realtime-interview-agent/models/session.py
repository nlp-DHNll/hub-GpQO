"""Business configuration and transcript models for one realtime interview."""
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

from .interview import InterviewQuestion


class DuplexSessionConfig(BaseModel):
    """运行一场实时语音会话所需的配置；API key 只在内存中使用。"""
    api_key: str = Field(repr=False)
    archive_id: str = ""
    topic: str = ""
    title: str = "模拟面试"
    resume: str = ""
    evaluation_criteria: str = ""
    instructions: str = ""
    questions: list[Union[InterviewQuestion, str]] = Field(default_factory=list)
    opening: str = ""
    closing: str = ""
    agent_role: str = ""
    voice: Optional[str] = None
    speed: int = 0
    loudness: int = 0
    dialog_id: Optional[str] = None


class InterviewTranscriptEntry(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    ts: Optional[str] = None
