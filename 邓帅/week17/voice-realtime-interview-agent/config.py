"""读取运行配置，并集中维护服务端使用的环境变量与默认值。"""
import os
from pathlib import Path


def load_env_file(path=".env"):  # noqa: ANN001 - 接受 str 或 Path
    """解析简化版 .env；进程环境变量会在 _setting 中拥有更高优先级。"""
    values = {}
    env_path = Path(path)
    if not env_path.exists():
        return values
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def merge_env_files(start_dir):
    """从起始目录逐级向上收集 .env 并合并；越近的目录优先级越高，但空值占位不遮蔽上级。"""
    start = Path(start_dir).resolve()
    merged = {}
    for directory in reversed([start, *start.parents]):
        for key, value in load_env_file(directory / ".env").items():
            if value:
                merged[key] = value
            else:
                merged.setdefault(key, "")
    return merged


ENV = merge_env_files(Path(__file__).resolve().parent)

# 上级项目 .env 常只配置一套 OpenAI 兼容凭据；按这些备用名回退读取。
FALLBACK_KEY_NAMES = {
    "DASHSCOPE_API_KEY": ("API_KEY",),
    "OPENAI_API_KEY": ("API_KEY",),
    "OPENAI_BASE_URL": ("BASE_URL",),
    "OPENAI_MODEL": ("BASE_MODEL",),
}


def _setting(name, default=""):
    """按“进程环境变量、.env、默认值”的顺序读取单项配置，再尝试备用名。"""
    names = (name, *FALLBACK_KEY_NAMES.get(name, ()))
    for source in (os.getenv, ENV.get):
        for candidate in names:
            value = source(candidate, "")
            if value:
                return value
    return default


UPSTREAM_HOST = _setting("UPSTREAM_HOST")
UPSTREAM_PATH = _setting("UPSTREAM_PATH")
UPSTREAM_MODEL = _setting("UPSTREAM_MODEL")
DEFAULT_VOICE = _setting("DEFAULT_VOICE")
JEV_URL = _setting("JEV_URL")
JEV_MODEL = _setting("JEV_MODEL")
DATA_DIR = _setting("DATA_DIR")
ENV_KEY_NAMES = ("DOUBAO_API_KEY", "SEEDUPLEX_API_KEY", "ARK_API_KEY", "VOLC_API_KEY")

# 浏览器异常退出或未正常结束通话时，由服务端超时规则兜底释放上游会话。
MAX_CALL_SECONDS = int(_setting("MAX_CALL_SECONDS", str(20 * 60)))
MAX_CALL_GRACE_SECONDS = int(_setting("MAX_CALL_GRACE_SECONDS", "30"))
AUDIO_IDLE_SECONDS = int(_setting("AUDIO_IDLE_SECONDS", "10"))

# 面试进行中每隔多少秒对当前累计转写做一次 JEV 实时评分。
LIVE_SCORE_INTERVAL_SECONDS = int(_setting("LIVE_SCORE_INTERVAL_SECONDS", "60"))

OPENAI_BASE_URL_KEY = "OPENAI_BASE_URL"
OPENAI_MODEL_KEY = "OPENAI_MODEL"


def env_api_key():
    """读取语音服务密钥，兼容项目支持的多个环境变量名称。"""
    for name in ENV_KEY_NAMES:
        value = os.getenv(name) or ENV.get(name, "")
        if value:
            return value
    return ""


def openai_env():
    """返回面试准备阶段调用题目生成模型所需的配置。"""
    api_key = _setting("OPENAI_API_KEY")
    base_url = _setting(OPENAI_BASE_URL_KEY)
    model = _setting(OPENAI_MODEL_KEY, "gpt-4o")
    return api_key, base_url, model


def jev_api_key():
    """返回面试结束后 JEV 评估使用的 DashScope 密钥。"""
    return _setting("DASHSCOPE_API_KEY")
