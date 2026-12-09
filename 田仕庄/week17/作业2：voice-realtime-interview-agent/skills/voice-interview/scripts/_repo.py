"""定位 voice-realtime-interview-agent 仓库根目录。"""
import os
from pathlib import Path

MARKERS = ("main_server.py", "models", "service")


def _looks_like_repo(path: Path) -> bool:
    return all((path / marker).exists() for marker in MARKERS)


def repo_root() -> Path:
    """优先使用环境变量，其次从当前目录向上查找，最后回退到技能所在仓库。"""
    configured = os.getenv("VOICE_INTERVIEW_REPO", "").strip()
    if configured:
        root = Path(configured).expanduser().resolve()
        if _looks_like_repo(root):
            return root
        raise SystemExit(f"VOICE_INTERVIEW_REPO 不是有效仓库根目录：{root}")

    current = Path.cwd().resolve()
    for candidate in (current, *current.parents):
        if _looks_like_repo(candidate):
            return candidate

    bundled = Path(__file__).resolve().parents[3]
    if _looks_like_repo(bundled):
        return bundled
    raise SystemExit("找不到仓库根目录，请在仓库内运行，或设置 VOICE_INTERVIEW_REPO 指向仓库根")
