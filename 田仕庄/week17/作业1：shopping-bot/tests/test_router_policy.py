"""路由策略：预设、显式覆盖、按意图覆盖与环境变量优先级。"""

from __future__ import annotations

from pathlib import Path

import pytest

from shopbot.config import loader

load_router_policy = loader.load_router_policy


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "router_policy.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _yaml(router_policy_path: Path, *blocks: str, replace: tuple[str, str] | None = None) -> str:
    text = router_policy_path.read_text(encoding="utf-8")
    if replace is not None:
        text = text.replace(*replace)
    return text + "".join(f"\n{block}\n" for block in blocks)


def test_balanced_defaults(router_policy_path: Path) -> None:
    policy = load_router_policy(router_policy_path, environ={})
    assert policy.active_preset == "balanced"
    assert policy.is_shopping.threshold == pytest.approx(0.5)
    assert policy.is_shopping.fallback == "unknown"
    assert policy.intent.threshold == pytest.approx(0.8)
    assert policy.intent.fallback == "rejudge"
    assert policy.rejudge.model == "qwen-flash"
    assert policy.rejudge.max_retries == 1
    assert policy.rejudge.timeout_s == 15


def test_preset_switch(router_policy_path: Path, tmp_path: Path) -> None:
    policy = load_router_policy(
        _write(
            tmp_path,
            _yaml(router_policy_path, replace=("active_preset: balanced", "active_preset: strict")),
        ),
        environ={},
    )
    assert policy.is_shopping.threshold == pytest.approx(0.7)
    assert policy.intent.threshold == pytest.approx(0.9)


def test_explicit_override_beats_preset(router_policy_path: Path, tmp_path: Path) -> None:
    policy = load_router_policy(
        _write(
            tmp_path,
            _yaml(
                router_policy_path,
                "is_shopping:\n  threshold: 0.6\n  fallback: unknown",
                "intent:\n  threshold: 0.85\n  fallback: rejudge",
            ),
        ),
        environ={},
    )
    assert policy.is_shopping.threshold == pytest.approx(0.6)
    assert policy.intent.threshold == pytest.approx(0.85)


def test_per_intent_override(router_policy_path: Path, tmp_path: Path) -> None:
    policy = load_router_policy(
        _write(
            tmp_path,
            _yaml(router_policy_path, "overrides:\n  return:\n    threshold: 0.9\n    fallback: rejudge"),
        ),
        environ={},
    )
    assert policy.for_intent("return").threshold == pytest.approx(0.9)
    assert policy.for_intent("presale").threshold == pytest.approx(0.8)


def test_env_preset_overrides_yaml(router_policy_path: Path) -> None:
    policy = load_router_policy(router_policy_path, environ={"ROUTER_PRESET": "lenient"})
    assert policy.is_shopping.threshold == pytest.approx(0.3)
    assert policy.intent.threshold == pytest.approx(0.6)
    assert policy.intent.fallback == "accept"


def test_env_thresholds_override(router_policy_path: Path) -> None:
    policy = load_router_policy(
        router_policy_path,
        environ={
            "ROUTER_INTENT_THRESHOLD": "0.85",
            "ROUTER_OVERRIDE_RETURN_THRESHOLD": "0.95",
        },
    )
    assert policy.intent.threshold == pytest.approx(0.85)
    assert policy.for_intent("return").threshold == pytest.approx(0.95)


def test_is_shopping_accept_equals_unknown(router_policy_path: Path) -> None:
    policy = load_router_policy(
        router_policy_path, environ={"ROUTER_IS_SHOPPING_FALLBACK": "accept"}
    )
    assert policy.is_shopping.fallback == "unknown"


def test_invalid_threshold_rejected(router_policy_path: Path, tmp_path: Path) -> None:
    text = _yaml(router_policy_path, replace=("threshold: 0.5", "threshold: 1.5"))
    with pytest.raises(ValueError):
        load_router_policy(_write(tmp_path, text), environ={})


def test_unknown_router_env_rejected(router_policy_path: Path) -> None:
    with pytest.raises(ValueError):
        load_router_policy(router_policy_path, environ={"ROUTER_TYPO_KEY": "1"})


def test_overrides_is_shopping_rejected(router_policy_path: Path, tmp_path: Path) -> None:
    text = _yaml(
        router_policy_path,
        "overrides:\n  is_shopping:\n    threshold: 0.5\n    fallback: unknown",
    )
    with pytest.raises(ValueError):
        load_router_policy(_write(tmp_path, text), environ={})


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
