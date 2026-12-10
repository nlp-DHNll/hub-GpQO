import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
DECISION_MODEL = os.getenv("DECISION_MODEL", "decision-model")
DECISION_URL = os.getenv(
    "DECISION_URL", "https://maas.qianwenaiapi.com/compatible-mode/v1/systemone"
)

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
CHAT_MODEL = os.getenv("CHAT_MODEL", "deepseek-chat")

SHOPPING_THRESHOLD = float(os.getenv("SHOPPING_THRESHOLD", "0.5"))
