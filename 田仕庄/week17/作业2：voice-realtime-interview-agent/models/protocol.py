"""Upstream speech protocol payloads and realtime event envelopes."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from .common import FlexibleModel


class SessionEvent(FlexibleModel):
    """实时事件信封；上游事件体按协议保留为扩展字段。"""
    type: str
    ts: Union[int, float]


class UpstreamClientEvent(FlexibleModel):
    """Base envelope for messages sent to the realtime speech provider."""
    type: str
    event_id: Optional[str] = None


class RealtimeAudioFormat(BaseModel):
    type: Literal["pcm", "ogg_opus"]
    sample_rate: int


class RealtimeAudioInput(BaseModel):
    format: RealtimeAudioFormat


class RealtimeAudioOutput(BaseModel):
    format: RealtimeAudioFormat
    voice: str
    speed: int
    loudness: int


class RealtimeAudioConfig(BaseModel):
    input: RealtimeAudioInput
    output: RealtimeAudioOutput


class RealtimeSessionConfig(BaseModel):
    model: str
    instructions: str
    audio: RealtimeAudioConfig
    id: Optional[str] = None


class DuplexSessionCreateEvent(UpstreamClientEvent):
    type: Literal["session.create"] = "session.create"
    session: RealtimeSessionConfig
    extension: dict[str, Any] = Field(default_factory=lambda: {"extra": {"enable_proactive_speak": True}})


class InputAudioAppendEvent(UpstreamClientEvent):
    type: Literal["input_audio_buffer.append"] = "input_audio_buffer.append"
    audio: str
    event_id: str


class InputAudioMuteEvent(UpstreamClientEvent):
    type: Literal["input_audio_mute.commit", "input_audio_unmute.commit"]
    event_id: str


class SpeechTextCommitEvent(UpstreamClientEvent):
    type: Literal["speech_text_buffer.commit"] = "speech_text_buffer.commit"
    text: str
    event_id: str


class InputAudioCommitEvent(UpstreamClientEvent):
    type: Literal["input_audio_buffer.commit"] = "input_audio_buffer.commit"
    event_id: str


class InputTextContent(BaseModel):
    type: Literal["input_text"] = "input_text"
    text: str


class UserConversationMessage(BaseModel):
    type: Literal["message"] = "message"
    role: Literal["user"] = "user"
    content: list[InputTextContent]


class ConversationItemCreateEvent(UpstreamClientEvent):
    type: Literal["conversation.item.create"] = "conversation.item.create"
    item: UserConversationMessage
    event_id: str


class ResponseCreateEvent(UpstreamClientEvent):
    type: Literal["response.create"] = "response.create"
    event_id: str


class SessionCloseEvent(UpstreamClientEvent):
    type: Literal["session.close"] = "session.close"
    event_id: str
