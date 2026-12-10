"""配置解析：向上合并 .env，并兼容共享密钥名。"""
import config


def test_merge_env_files_prefers_nearest_directory(tmp_path):
    root = tmp_path / "root"
    project = root / "week" / "project"
    project.mkdir(parents=True)
    (root / ".env").write_text('API_KEY="root-key"\nBASE_MODEL=qwen-max\nJEV_URL=http://root\n', encoding="utf-8")
    (project / ".env").write_text("JEV_URL=http://project\n", encoding="utf-8")

    env = config.merge_env_files(project)

    assert env["API_KEY"] == "root-key"
    assert env["BASE_MODEL"] == "qwen-max"
    assert env["JEV_URL"] == "http://project"


def test_merge_env_files_lets_empty_placeholders_fall_through_to_parent(tmp_path):
    root = tmp_path / "root"
    project = root / "week" / "project"
    project.mkdir(parents=True)
    (root / ".env").write_text('DOUBAO_API_KEY="parent-key"\nOPENAI_MODEL=parent-model\n', encoding="utf-8")
    # 项目 .env 用空值占位，不应遮蔽上级目录已填写的真实值。
    (project / ".env").write_text("DOUBAO_API_KEY=\nOPENAI_MODEL=\nJEV_URL=http://project\n", encoding="utf-8")

    env = config.merge_env_files(project)

    assert env["DOUBAO_API_KEY"] == "parent-key"
    assert env["OPENAI_MODEL"] == "parent-model"
    assert env["JEV_URL"] == "http://project"


def test_setting_falls_back_to_shared_key_names(monkeypatch):
    monkeypatch.setattr(config, "ENV", {
        "API_KEY": "shared-key",
        "BASE_URL": "http://llm.example/v1",
        "BASE_MODEL": "qwen-flash",
        "DASHSCOPE_API_KEY": "dash-key",
    })
    for name in ("DASHSCOPE_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "API_KEY", "BASE_URL", "BASE_MODEL"):
        monkeypatch.delenv(name, raising=False)

    assert config._setting("DASHSCOPE_API_KEY") == "dash-key"
    assert config._setting("OPENAI_API_KEY") == "shared-key"
    assert config._setting("OPENAI_BASE_URL") == "http://llm.example/v1"
    assert config._setting("OPENAI_MODEL") == "qwen-flash"


def test_process_environment_still_wins_over_env_files(monkeypatch):
    monkeypatch.setattr(config, "ENV", {"API_KEY": "file-key", "OPENAI_MODEL": "file-model"})
    monkeypatch.setenv("OPENAI_MODEL", "env-model")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert config._setting("OPENAI_MODEL") == "env-model"
    assert config._setting("OPENAI_API_KEY") == "file-key"


def test_live_score_interval_defaults_to_sixty_seconds():
    assert config.LIVE_SCORE_INTERVAL_SECONDS == 60
