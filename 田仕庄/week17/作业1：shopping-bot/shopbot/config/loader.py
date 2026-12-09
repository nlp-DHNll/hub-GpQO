"""配置加载：YAML + 环境变量覆盖，优先级低 → 高：代码默认值、预设、YAML、环境变量。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from shopbot.config.schema import (
    INTENT_NAMES,
    Intent,
    QuestionOverride,
    QuestionPolicy,
    RejudgeConfig,
    RouterPolicy,
    RouterPolicyFile,
    Settings,
)

_ROUTER_ENV_KEYS = {
    "ROUTER_PRESET",
    "ROUTER_IS_SHOPPING_THRESHOLD",
    "ROUTER_IS_SHOPPING_FALLBACK",
    "ROUTER_INTENT_THRESHOLD",
    "ROUTER_INTENT_FALLBACK",
    "ROUTER_REJUDGE_MODEL",
    "ROUTER_REJUDGE_MAX_RETRIES",
} | {
    f"ROUTER_OVERRIDE_{intent.upper()}_{field}"
    for intent in INTENT_NAMES
    for field in ("THRESHOLD", "FALLBACK")
}


class ConfigError(ValueError):
    """配置文件缺失、格式错误或环境变量非法。"""


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"配置文件不存在：{path}") from exc
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"配置文件不是合法 YAML：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"配置文件顶层必须是映射：{path}")
    return data


def _resolve_env(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    if environ is not None:
        return environ
    load_dotenv(override=False)
    return os.environ


def _check_router_env(env: Mapping[str, str]) -> None:
    unknown = sorted(key for key in env if key.startswith("ROUTER_") and key not in _ROUTER_ENV_KEYS)
    if unknown:
        raise ConfigError(f"未支持的路由环境变量：{', '.join(unknown)}")


def _merge(base: QuestionPolicy, override: QuestionOverride | None) -> QuestionPolicy:
    if override is None:
        return base
    data = base.model_dump()
    if override.threshold is not None:
        data["threshold"] = override.threshold
    if override.fallback is not None:
        data["fallback"] = override.fallback
    return QuestionPolicy.model_validate(data)


def _env_override(env: Mapping[str, str], prefix: str) -> QuestionOverride:
    return QuestionOverride(
        threshold=env.get(f"{prefix}_THRESHOLD"),
        fallback=env.get(f"{prefix}_FALLBACK"),
    )


def load_router_policy(
    path: Path, environ: Mapping[str, str] | None = None
) -> RouterPolicy:
    env = _resolve_env(environ)
    _check_router_env(env)

    file = RouterPolicyFile.model_validate(_read_yaml(path))
    active = env.get("ROUTER_PRESET", file.active_preset)
    if active not in file.presets:
        raise ConfigError(f"active_preset 未在 presets 中定义：{active}")

    preset = file.presets[active]  # type: ignore[index]
    is_shopping = _merge(preset.is_shopping, file.is_shopping)
    intent = _merge(preset.intent, file.intent)

    overrides: dict[Intent, QuestionPolicy] = {
        name: _merge(intent, override) for name, override in file.overrides.items()
    }

    is_shopping = _merge(is_shopping, _env_override(env, "ROUTER_IS_SHOPPING"))
    intent = _merge(intent, _env_override(env, "ROUTER_INTENT"))
    for name in INTENT_NAMES:
        override = _env_override(env, f"ROUTER_OVERRIDE_{name.upper()}")
        if override.threshold is not None or override.fallback is not None:
            overrides[name] = _merge(overrides.get(name, intent), override)

    # is_shopping 没有 accept 语义：accept 等价于 unknown
    if is_shopping.fallback == "accept":
        is_shopping = is_shopping.model_copy(update={"fallback": "unknown"})

    rejudge_data = file.rejudge.model_dump()
    if "ROUTER_REJUDGE_MODEL" in env:
        rejudge_data["model"] = env["ROUTER_REJUDGE_MODEL"]
    if "ROUTER_REJUDGE_MAX_RETRIES" in env:
        rejudge_data["max_retries"] = env["ROUTER_REJUDGE_MAX_RETRIES"]

    return RouterPolicy(
        active_preset=active,  # type: ignore[arg-type]
        is_shopping=is_shopping,
        intent=intent,
        overrides=overrides,
        rejudge=RejudgeConfig.model_validate(rejudge_data),
    )


def load_settings(path: Path, environ: Mapping[str, str] | None = None) -> Settings:
    env = _resolve_env(environ)
    settings = Settings.model_validate(_read_yaml(path))

    if "DASHSCOPE_WORKSPACE_ID" in env:
        settings.workspace_id = env["DASHSCOPE_WORKSPACE_ID"]
    if "DASHSCOPE_REGION" in env:
        settings.region = env["DASHSCOPE_REGION"]
    return settings


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    settings = load_settings(root / "resources" / "settings.yaml")
    policy = load_router_policy(root / "resources" / "router_policy.yaml")
    print(f"model={settings.model} preset={policy.active_preset}")
    print(
        "is_shopping="
        f"{policy.is_shopping.threshold}/{policy.is_shopping.fallback} "
        f"intent={policy.intent.threshold}/{policy.intent.fallback}"
    )


if __name__ == "__main__":
    main()
