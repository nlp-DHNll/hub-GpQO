"""运行配置：从 backend/ 逐级向上合并 .env（近的覆盖远的），进程环境变量优先。

不用裸 load_dotenv()：它只认向上找到的第一个 .env，在 作业一/.env 里写一行覆盖
会把上级 邓帅/.env 的 API_KEY 挡掉。
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values

BACKEND_DIR = Path(__file__).resolve().parent

DEFAULT_JEV_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1/systemone"
DEFAULT_JEV_MODEL = "decision-model"
QUESTION_MAX_LENGTH = 500
MOCK_MODE_VALUES = {"1", "true", "yes", "on"}


def merge_env_files(start_dir: Path) -> dict[str, str]:
    """收集 start_dir 及其每一级上级目录的 .env；越近的目录优先级越高。

    空值（如只占位的 `API_KEY=`）不写入，避免遮蔽上级已有的值。
    """
    merged: dict[str, str] = {}
    for directory in reversed([start_dir, *start_dir.parents]):
        env_path = directory / ".env"
        if not env_path.is_file():
            continue
        for key, value in dotenv_values(env_path).items():
            if value:
                merged[key] = value
    return merged


_ENV = merge_env_files(BACKEND_DIR)


def setting(name: str, default: str = "", *fallbacks: str) -> str:
    """按“进程环境变量 → .env → 备用名 → 默认值”的顺序取第一个非空值。"""
    for candidate in (name, *fallbacks):
        value = os.getenv(candidate) or _ENV.get(candidate, "")
        if value:
            return value
    return default


def jev_api_key() -> str:
    """JEV 用的 DashScope 密钥；未单独配置时回退 Agent 回复用的 API_KEY。"""
    return setting("DASHSCOPE_API_KEY", "", "API_KEY")


def llm_settings() -> tuple[str, str, str]:
    """Agent 回复用的 (api_key, base_url, model)。"""
    return setting("API_KEY"), setting("BASE_URL"), setting("BASE_MODEL")


JEV_URL = setting("JEV_URL", DEFAULT_JEV_URL)
JEV_MODEL = setting("JEV_MODEL", DEFAULT_JEV_MODEL)


def is_mock_mode(value: str) -> bool:
    """MOCK_MODE 的真值判定：1 / true / yes / on（不分大小写）。"""
    return value.strip().lower() in MOCK_MODE_VALUES


MOCK_MODE = is_mock_mode(setting("MOCK_MODE", "0"))
