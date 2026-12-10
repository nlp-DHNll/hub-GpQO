"""FastAPI routes for browsing local interview archives."""
import mimetypes
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from storage.archive import list_archives
from service.review import read_review, write_review_summary
from service.history_management import search_history, rename_archive, delete_archive
from service.comparison import compare_archives
from service.export import export_archive
from models import RenameArchiveRequest, DeleteArchiveRequest, ExportRequest

from .dependencies import archive_or_404


router = APIRouter()


@router.get("/history")
def history_list(query: str = "", status: str = "", date_from: str = "", date_to: str = ""):
    return {"ok": True, "items": search_history(query, status, date_from, date_to)}


@router.get("/history/compare")
def history_compare(left: str, right: str):
    return compare_archives(left, right)


@router.post("/history/{session_id}/rename")
def history_rename(session_id: str, payload: RenameArchiveRequest):
    return rename_archive(session_id, payload.title)


@router.post("/history/{session_id}/delete")
def history_delete(session_id: str, payload: DeleteArchiveRequest):
    return delete_archive(session_id, payload.confirm_session_id)


@router.post("/history/{session_id}/export")
def history_export(session_id: str, payload: ExportRequest):
    return export_archive(session_id, payload)


@router.get("/history/{session_id}/file")
def history_file(session_id: str, name: str = Query(default="")):
    archive = archive_or_404(session_id, "file not found")
    try:
        if name == "summary.md":
            with archive.exclusive():
                write_review_summary(archive)
        content = archive.read_file(name)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="file not found") from exc
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)},
    )


@router.get("/history/{session_id}")
def history_detail(session_id: str):
    archive = archive_or_404(session_id)
    detail = archive.detail()
    if archive.read_json("session_config.json"):
        detail.update(read_review(session_id))
    return {"ok": True, **detail}
