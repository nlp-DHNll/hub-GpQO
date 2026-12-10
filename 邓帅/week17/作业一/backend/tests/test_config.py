"""配置：.env 逐级合并（近的覆盖远的、空值不遮蔽）与取值优先级。"""

from pathlib import Path

import config


def _write_env(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_merge_prefers_nearer_file_and_skips_empty_values(tmp_path: Path) -> None:
    _write_env(tmp_path / ".env", 'API_KEY="outer-key"\nBASE_MODEL=qwen-max\n')
    _write_env(tmp_path / "a" / ".env", "API_KEY=\nBASE_MODEL=qwen-flash\n")

    merged = config.merge_env_files(tmp_path / "a" / "b")

    assert merged == {"API_KEY": "outer-key", "BASE_MODEL": "qwen-flash"}


def test_setting_prefers_process_env_over_env_file(monkeypatch) -> None:
    monkeypatch.setattr(config, "_ENV", {"BASE_MODEL": "from-env-file"})
    monkeypatch.delenv("BASE_MODEL", raising=False)
    assert config.setting("BASE_MODEL") == "from-env-file"

    monkeypatch.setenv("BASE_MODEL", "from-process")
    assert config.setting("BASE_MODEL") == "from-process"


def test_jev_key_falls_back_to_api_key_then_empty(monkeypatch) -> None:
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)

    monkeypatch.setattr(config, "_ENV", {"API_KEY": "shared-key"})
    assert config.jev_api_key() == "shared-key"

    monkeypatch.setattr(config, "_ENV", {})
    assert config.jev_api_key() == ""


def test_is_mock_mode() -> None:
    assert config.is_mock_mode("1")
    assert config.is_mock_mode(" TRUE ")
    assert config.is_mock_mode("yes")
    assert not config.is_mock_mode("0")
    assert not config.is_mock_mode("")
