"""Index archived interviews for the history browser."""
import json
import threading
from typing import Any

from pydantic import ValidationError

from models import InterviewArchiveMetadata, InterviewArchiveSummary

from . import archive as archive_module
from .names import METADATA_FILE

_CACHE_LOCK = threading.Lock()
_CACHE_KEY: tuple[str, tuple[tuple[str, int], ...]] | None = None
_CACHE_ITEMS: list[dict[str, Any]] = []


def _signature() -> tuple[str, tuple[tuple[str, int], ...]]:
    """用目录名与 metadata 修改时间判断是否需要重新扫描。"""
    root = archive_module.ARCHIVE_ROOT
    entries = []
    if root.is_dir():
        for path in root.iterdir():
            if not path.is_dir() or not archive_module.SESSION_ID_RE.fullmatch(path.name):
                continue
            try:
                entries.append((path.name, (path / METADATA_FILE).stat().st_mtime_ns))
            except OSError:
                continue
    return str(root), tuple(sorted(entries))


def _read_summary(path):
    try:
        with (path / METADATA_FILE).open("r", encoding="utf-8") as stream:
            metadata = InterviewArchiveMetadata.model_validate(json.load(stream))
    except (OSError, json.JSONDecodeError, ValidationError):
        return None
    files = sorted(p.name for p in path.iterdir() if p.is_file() and not p.name.startswith("."))
    summary = InterviewArchiveSummary.model_validate({
        **metadata.model_dump(mode="json", exclude_unset=True),
        "files": files,
    })
    return summary.api_dump()


def _scan() -> list[dict[str, Any]]:
    root = archive_module.ARCHIVE_ROOT
    if not root.is_dir():
        return []
    items = []
    for path in root.iterdir():
        if not path.is_dir() or not archive_module.SESSION_ID_RE.fullmatch(path.name):
            continue
        summary = _read_summary(path)
        if summary is not None:
            items.append(summary)
    items.sort(key=lambda item: item.get("updated_at") or item.get("created_at") or "", reverse=True)
    return items


def list_archives(limit: int = 100) -> list[dict[str, Any]]:
    """列出最近更新的面试归档；目录签名未变化时复用上次扫描结果。"""
    global _CACHE_KEY, _CACHE_ITEMS
    key = _signature()
    with _CACHE_LOCK:
        if key != _CACHE_KEY:
            _CACHE_ITEMS = _scan()
            _CACHE_KEY = key
        items = _CACHE_ITEMS
    return [dict(item) for item in items[:max(1, min(int(limit), 500))]]
