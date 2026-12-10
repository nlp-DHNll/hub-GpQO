"""历史筛选和受保护的本地管理；删除仅作用于确认过的非活动归档。"""
import shutil
import stat
from contextlib import ExitStack
from datetime import date

from storage.archive import SessionArchive, _lock_for, list_archives
from .session import STATE


def search_history(query="", status="", date_from="", date_to=""):
    """创建日期按归档 UTC 日期筛选；先过滤再限制条数。"""
    for value in (date_from, date_to):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("日期格式应为 YYYY-MM-DD") from exc
    if date_from and date_to and date_from > date_to:
        raise ValueError("开始日期不能晚于结束日期")
    needle = query.strip().casefold()
    output = []
    for row in list_archives(limit=None):
        day = (row.get("created_at") or "")[:10]
        if needle and needle not in " ".join(str(row.get(k) or "") for k in ("title", "role_summary")).casefold():
            continue
        if status and row.get("status") != status:
            continue
        if (date_from and day < date_from) or (date_to and day > date_to):
            continue
        output.append(row)
    return output[:500]


def rename_archive(session_id, title):
    title = title.strip()
    if not title:
        raise ValueError("名称不能为空")
    archive = SessionArchive(session_id)
    with archive.exclusive():
        if not archive.exists():
            raise ValueError("档案不存在")
        archive.update_metadata(title=title)
    return {"ok": True}


def _safe_delete_path(archive):
    """拒绝链接/Windows 重解析点；递归删除前校验根与每个目录的绝对路径。"""
    from storage.archive import ARCHIVE_ROOT
    root, target = ARCHIVE_ROOT.resolve(), archive.path.resolve()
    if target == root or target.parent != root or archive.path.is_symlink():
        raise ValueError("归档路径不安全，拒绝删除")
    pending = [archive.path]
    while pending:
        path = pending.pop()
        attrs = getattr(path.lstat(), "st_file_attributes", 0)
        if path.is_symlink() or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT or not path.resolve().is_relative_to(target):
            raise ValueError("归档含链接或重解析点，拒绝删除")
        if path.is_dir():
            pending.extend(path.iterdir())
    return target


def delete_archive(session_id, confirmation):
    """非阻塞获取阶段锁；正在生成或使用中的档案不得排队后悄悄删除。"""
    archive = SessionArchive(session_id)
    if confirmation != session_id:
        raise ValueError("请确认删除本场全部资料、转写及报告")
    from .session_creation import _root_archive
    root = _root_archive(archive)
    with ExitStack() as stack:
        for key in (root.id, session_id + ":review", session_id + ":coach", session_id):
            lock = _lock_for(key)
            if not lock.acquire(blocking=False):
                raise ValueError("档案正在处理，请稍后重试")
            stack.callback(lock.release)
        if not archive.exists():
            raise ValueError("档案不存在")
        metadata = archive.read_json("metadata.json", {})
        if STATE.get(session_id) is not None or metadata.get("status") in {"active", "starting", "preparing", "materials_pending"}:
            raise ValueError("不能删除活动或正在准备的档案")
        # 与会话创建共用根锁；先删除子档案，再删除根，保留剩余档案的重连能力。
        rows = list_archives(limit=None)
        if any(row.get("preparation_id") == session_id for row in rows):
            raise ValueError("请先删除关联的重连档案，再删除本场准备档案")
        parents = [SessionArchive(row["session_id"]) for row in rows if row.get("latest_session_id") == session_id]
        for parent in parents:
            lock = _lock_for(parent.id)
            if not lock.acquire(blocking=False):
                raise ValueError("关联档案正在处理，请稍后重试")
            stack.callback(lock.release)
        target = _safe_delete_path(archive)
        shutil.rmtree(target)
        for parent in parents:
            parent.update_metadata(latest_session_id=None)
    return {"ok": True}
