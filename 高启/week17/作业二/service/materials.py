"""保存原始资料、提取统一正文并维护人工确认版本。"""
import base64
import binascii
from pathlib import Path

from agent.material_extraction import extract_images
from models.http import ConfirmMaterialsRequest, MaterialResponse, PrepareInterviewRequest
from models.interview import MaterialSnapshot
from service.documents import DOCUMENT_PARSER
from storage.archive import SessionArchive

IMAGE_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
EDITABLE_STATUSES = {"materials_pending", "materials_failed", "materials_ready", "prepared", "preparation_failed"}


def decode_upload(value: str) -> bytes:
    """按解码字节限制单文件 8 MB，拒绝空文件和无效编码。"""
    if len(value) > 12 * 1024 * 1024:
        raise ValueError("文件不能超过 8 MB")
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("文件编码无效") from exc
    if not data or len(data) > 8 * 1024 * 1024:
        raise ValueError("文件不能为空且不能超过 8 MB")
    return data


def _save_images(archive, images, prefix):
    sources, total = [], 0
    for index, image in enumerate(images, 1):
        data = decode_upload(image.content_base64)
        total += len(data)
        if total > 10 * 1024 * 1024:
            raise ValueError("同组图片合计不能超过 10 MB")
        name = f"{prefix}_{index:02d}{IMAGE_EXTENSIONS[image.mime_type]}"
        archive.write_bytes(name, data)
        sources.append(name)
    return sources


def _extract_sources(archive, names, label):
    reverse_types = {extension: mime for mime, extension in IMAGE_EXTENSIONS.items()}
    images = [{"mime_type": reverse_types[Path(name).suffix],
               "content_base64": base64.b64encode(archive.read_file(name)).decode("ascii")} for name in names]
    return extract_images(images, label)


def require_materials(archive, version, *, confirmed=True):
    """旧版本不可开始出题/会话；调用者在归档锁内使用。"""
    materials = archive.read_json("materials.json", model_type=MaterialSnapshot)
    if not materials or materials.version != version:
        raise ValueError("资料版本已变化，请重新读取并确认资料")
    if confirmed and (not materials.confirmed or materials.status != "ready"):
        raise ValueError("请先确认完整的岗位和简历正文")
    return materials


def prepare_materials(request: PrepareInterviewRequest) -> MaterialResponse:
    """识别失败返回档案 ID，重试可以复用已保存的上传文件。"""
    if request.preparation_id:
        archive = SessionArchive(request.preparation_id)
        if not archive.exists():
            raise ValueError("资料档案不存在")
    else:
        archive = SessionArchive.create(metadata={"status": "materials_pending", "title": request.title or "模拟面试"})
    with archive.exclusive():
        if request.preparation_id:
            materials = archive.read_json("materials.json", model_type=MaterialSnapshot)
            if not materials:
                raise ValueError("资料档案尚未完整保存，请重新上传")
            if request.material_version != materials.version:
                return MaterialResponse(ok=materials.status == "ready", preparation_id=archive.id,
                                        materials=materials, error=materials.error)
            if materials.status != "failed":
                return MaterialResponse(preparation_id=archive.id, materials=materials)
            if archive.read_json("metadata.json").get("status") not in EDITABLE_STATUSES:
                raise ValueError("已开始的面试资料不可修改")
            # 每次显式重试推进版本；排队的旧请求只读回结果，不重复收费调用。
            materials.version += 1
            materials.error = "上次资料请求可能中断，请主动重试；外部服务可能已计费。"
            archive.write_json("materials.json", materials)
        else:
            materials = MaterialSnapshot(job_description=request.job_description.strip(), resume=request.resume.strip(), sources={})
            archive.write_text("job_original.txt", materials.job_description)
            archive.write_text("resume_original.txt", materials.resume)
            try:
                materials.sources["job_images"] = _save_images(archive, request.job_screenshots, "job_screenshot")
                materials.sources["resume_images"] = _save_images(archive, request.resume_images, "resume_image")
                if request.resume_document:
                    name = "resume_original" + Path(request.resume_document.filename).suffix.lower()
                    archive.write_bytes(name, decode_upload(request.resume_document.content_base64))
                    materials.sources["resume_document"] = [name]
                archive.write_json("preparation_request.json", request.model_dump(exclude={
                    "resume_document", "resume_images", "job_screenshots"}))
            except ValueError:
                archive.update_metadata(status="materials_failed")
                raise
        # 首次调用也先保存来源，异常退出后仍可从历史恢复原始文件。
        materials.status = "failed"
        archive.write_json("materials.json", materials)
        archive.update_metadata(status="materials_failed", material_version=materials.version)
        try:
            # 每组成功提取后立即保存，另一组失败时不重复识别已经成功的图片。
            for field, source_key, label in (("job_description", "job_images", "岗位资料"), ("resume", "resume_images", "简历")):
                cache_name = source_key + "_text.txt"
                names = materials.sources.get(source_key, [])
                if names:
                    extracted = archive.read_text(cache_name)
                    if not extracted:
                        extracted = _extract_sources(archive, names, label)
                        archive.write_text(cache_name, extracted)
                    original = archive.read_text("job_original.txt" if field == "job_description" else "resume_original.txt")
                    setattr(materials, field, "\n\n".join(filter(None, [original, extracted])))
            docs = materials.sources.get("resume_document", [])
            if docs:
                materials.resume = DOCUMENT_PARSER.parse(docs[0], archive.read_file(docs[0]))
            if not materials.job_description.strip() or not materials.resume.strip():
                raise ValueError("未获取完整正文，请补充岗位资料和简历")
            if max(len(materials.job_description), len(materials.resume)) > 60_000:
                raise ValueError("识别正文超过 6 万字，请缩减资料")
            materials.status, materials.error = "ready", ""
            archive.update_metadata(status="materials_ready", material_version=materials.version, last_error="")
        except Exception as exc:
            materials.status = "failed"
            materials.error = str(exc) if isinstance(exc, ValueError) else "资料识别失败，结果可能不确定；请检查视觉服务后主动重试，或改用文字文档。"
            archive.update_metadata(status="materials_failed", last_error=materials.error)
        archive.write_json("materials.json", materials)
        return MaterialResponse(ok=materials.status == "ready", preparation_id=archive.id,
                                materials=materials, error=materials.error)


def confirm_materials(request: ConfirmMaterialsRequest) -> MaterialResponse:
    """保存人工校正结果，旧题目保留供追溯，但不再允许用于新会话。"""
    archive = SessionArchive(request.preparation_id)
    with archive.exclusive():
        if archive.read_json("practice.json"):
            raise ValueError("单题重练固定使用来源资料，请新建普通面试修改资料")
        materials = require_materials(archive, request.material_version, confirmed=False)
        if archive.read_json("metadata.json", {}).get("status") not in EDITABLE_STATUSES:
            raise ValueError("已开始的面试资料不可修改")
        job, resume = request.job_description.strip(), request.resume.strip()
        if not job or not resume:
            raise ValueError("岗位和简历正文不能为空")
        if materials.confirmed and materials.job_description == job and materials.resume == resume:
            return MaterialResponse(preparation_id=archive.id, materials=materials)
        materials = materials.model_copy(update={"version": materials.version + 1, "job_description": job,
                                                 "resume": resume, "confirmed": True, "status": "ready", "error": ""})
        archive.write_json("materials.json", materials)
        archive.write_text("job_description.txt", job)
        archive.write_text("resume.txt", resume)
        archive.update_metadata(status="materials_ready", material_version=materials.version, last_error="")
        return MaterialResponse(preparation_id=archive.id, materials=materials)
