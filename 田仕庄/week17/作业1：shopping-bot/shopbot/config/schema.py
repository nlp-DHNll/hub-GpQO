"""配置模型：路由策略与运行设置。"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

Fallback = Literal["accept", "rejudge", "unknown"]
Intent = Literal["presale", "aftersale", "logistics", "return"]
INTENT_NAMES: tuple[Intent, ...] = get_args(Intent)
PresetName = Literal["strict", "balanced", "lenient"]


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class QuestionPolicy(_ConfigModel):
    threshold: float = Field(ge=0.0, le=1.0)
    fallback: Fallback


class QuestionOverride(_ConfigModel):
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    fallback: Fallback | None = None


class Preset(_ConfigModel):
    is_shopping: QuestionPolicy
    intent: QuestionPolicy


class RejudgeConfig(_ConfigModel):
    model: str = "qwen-flash"
    max_retries: int = Field(default=1, ge=0, le=3)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    timeout_s: float = Field(default=15.0, gt=0.0)


class RouterPolicyFile(_ConfigModel):
    presets: dict[PresetName, Preset]
    active_preset: PresetName = "balanced"
    is_shopping: QuestionOverride | None = None
    intent: QuestionOverride | None = None
    overrides: dict[Intent, QuestionOverride] = Field(default_factory=dict)
    rejudge: RejudgeConfig = Field(default_factory=RejudgeConfig)


class RouterPolicy(_ConfigModel):
    active_preset: PresetName
    is_shopping: QuestionPolicy
    intent: QuestionPolicy
    overrides: dict[Intent, QuestionPolicy] = Field(default_factory=dict)
    rejudge: RejudgeConfig = Field(default_factory=RejudgeConfig)

    def for_intent(self, intent: Intent) -> QuestionPolicy:
        return self.overrides.get(intent, self.intent)


class ContextSettings(_ConfigModel):
    max_turns: int = Field(default=10, ge=1)
    max_chars: int = Field(default=24000, ge=1)
    router_history_max_chars: int = Field(default=4000, ge=1)


class SessionSettings(_ConfigModel):
    order_ids: frozenset[str] = Field(default_factory=frozenset)


class DecisionSettings(_ConfigModel):
    timeout_s: float = Field(default=15.0, gt=0.0)
    max_retries: int = Field(default=1, ge=0, le=3)


class LLMSettings(_ConfigModel):
    timeout_s: float = Field(default=30.0, gt=0.0)
    max_retries: int = Field(default=1, ge=0, le=3)


class AgentSettings(_ConfigModel):
    max_tool_rounds: int = Field(default=5, ge=1)
    max_turn_seconds: float = Field(default=60.0, gt=0.0)


class Settings(_ConfigModel):
    workspace_id: str | None = None
    region: str | None = None
    model: str = "qwen-flash"
    context: ContextSettings = Field(default_factory=ContextSettings)
    session: SessionSettings = Field(default_factory=SessionSettings)
    decision: DecisionSettings = Field(default_factory=DecisionSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    agent: AgentSettings = Field(default_factory=AgentSettings)


def main() -> None:
    print(Settings().model_dump_json(indent=2))


if __name__ == "__main__":
    main()
