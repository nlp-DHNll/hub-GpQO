"""共享 fixture：样本数据与配置文件路径。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def decision_responses() -> dict[str, dict]:
    return json.loads((FIXTURE_DIR / "decision_responses.json").read_text(encoding="utf-8"))


@pytest.fixture
def dialogue_samples() -> list[dict]:
    return json.loads((FIXTURE_DIR / "dialogue_samples.json").read_text(encoding="utf-8"))


@pytest.fixture
def faq_dir() -> Path:
    return REPO_ROOT / "resources" / "faq"


@pytest.fixture
def router_policy_path() -> Path:
    return REPO_ROOT / "resources" / "router_policy.yaml"


@pytest.fixture
def settings_path() -> Path:
    return REPO_ROOT / "resources" / "settings.yaml"


def main() -> None:
    raise SystemExit(pytest.main([str(Path(__file__).parent), "-q"]))


if __name__ == "__main__":
    main()
