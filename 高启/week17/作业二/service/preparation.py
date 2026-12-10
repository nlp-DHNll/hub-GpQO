"""从已确认的统一资料生成面试方案，失败可复用原资料重试。"""
import hashlib
import json
import uuid

from agent.base.llm_client import LLMClient
from agent.interview_preparation import InterviewQuestionAgent
from config import openai_env
from models import ConfirmPlanRequest, InterviewPlan, PrepareInterviewRequest, PrepareInterviewResponse
from models.http import ConfirmMaterialsRequest
from service.materials import confirm_materials, prepare_materials, require_materials, EDITABLE_STATUSES
from storage.archive import SessionArchive
from utils.time import now_iso

DIFFICULTY_LABELS = {"easy": "基础", "medium": "中等", "hard": "进阶"}


def validate_matches(plan, materials):
    """只保存可定位原文的引用；缺失证据不推出能力缺失。"""
    valid, rejected = [], 0
    for item in plan.match_analysis:
        job = item.job_quote.strip()
        if not job or job not in materials.job_description:
            rejected += 1
            continue
        quote = item.resume_quote.strip()
        if not quote or quote not in materials.resume:
            item = item.model_copy(update={"resume_quote": "", "pending": "未找到有效简历原文证据，待确认。"})
        valid.append(item.model_copy(update={"job_quote": job}))
    plan.match_analysis = valid
    plan.match_note = (f"已剔除 {rejected} 项无有效岗位出处的分析。" if rejected else "") + "准备信息；未找到证据不代表不具备能力，不替代面试评分。"
    return plan


def confirm_plan(request: ConfirmPlanRequest) -> PrepareInterviewResponse:
    """保存最终题目与模式；已开始或过期的方案不能再编辑。"""
    archive = SessionArchive(request.preparation_id)
    with archive.exclusive():
        if archive.read_json("practice.json"):
            raise ValueError("单题重练固定使用原题与参考标准，请直接开始或新建普通面试")
        materials = require_materials(archive, request.material_version)
        metadata = archive.read_json("metadata.json", {})
        plan = archive.read_json("plan.json", model_type=InterviewPlan)
        if metadata.get("status") != "prepared" or metadata.get("plan_version") != materials.version:
            raise ValueError("方案已过期或面试已开始，请重新准备")
        if not plan or plan.version != request.plan_version:
            raise ValueError("题目版本已变化，请重新读取方案")
        if request.questions is not None:
            if request.mode != "practice":
                raise ValueError("只有练习模式可以编辑题目")
            original = [(q.id, q.category) for q in plan.questions]
            if [(q.id, q.category) for q in request.questions] != original or len(set(q.id for q in request.questions)) != len(original):
                raise ValueError("题目 ID、顺序和分类必须与准备方案一致")
            if any(not q.question.strip() or any(len(point) > 4000 for point in q.expected_points) for q in request.questions):
                raise ValueError("题目不能为空，单条要点不能超过 4000 字")
            plan.questions = request.questions
        plan.version += 1
        archive.write_json(f"plan_v{plan.version}.json", plan)
        archive.write_json("plan.json", plan)
        archive.write_json("plan_confirmation.json", {
            "material_version": materials.version, "plan_version": plan.version,
            "mode": request.mode, "max_followups": request.max_followups})
        archive.update_metadata(question_plan_version=plan.version, mode=request.mode, max_followups=request.max_followups)
        return PrepareInterviewResponse(preparation_id=archive.id, plan=plan, material_version=materials.version,
                                        preparation_revision=metadata.get("preparation_revision", 0))


def prepare_interview(request: PrepareInterviewRequest) -> PrepareInterviewResponse:
    """缓存绑定资料版本、题量、难度和模型；失败不会被标为准备成功。"""
    if not request.preparation_id:
        response = prepare_materials(request)
        if not response.ok or request.resume_images or request.job_screenshots:
            return PrepareInterviewResponse(ok=False, preparation_id=response.preparation_id,
                                            material_version=response.materials.version,
                                            error=response.error or "请先核对并确认图片识别正文")
        # 兼容直接提交文字的旧客户端：正文已经由调用者提供。
        confirmed = confirm_materials(ConfirmMaterialsRequest(
            preparation_id=response.preparation_id, material_version=response.materials.version,
            job_description=response.materials.job_description, resume=response.materials.resume))
        request = request.model_copy(update={"preparation_id": response.preparation_id,
                                             "material_version": confirmed.materials.version})
    archive = SessionArchive(request.preparation_id)
    with archive.exclusive():
        if archive.read_json("practice.json"):
            raise ValueError("单题重练固定使用原方案，不能重新出题")
        materials = require_materials(archive, request.material_version)
        metadata = archive.read_json("metadata.json", {})
        if metadata.get("status") not in EDITABLE_STATUSES | {"preparing"}:
            raise ValueError("该档案已开始面试，请上传资料创建新方案")
        key, base_url, model = openai_env()
        settings = {"material_version": materials.version, "technical_question_count": request.technical_question_count,
                    "nontechnical_question_count": request.nontechnical_question_count, "difficulty": request.difficulty,
                    "model": model, "base_url": base_url, "schema_version": 2}
        fingerprint = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
        plan = archive.read_json("plan.json", model_type=InterviewPlan)
        revision = metadata.get("preparation_revision", 0)
        if metadata.get("status") == "prepared" and metadata.get("plan_fingerprint") == fingerprint and plan:
            return PrepareInterviewResponse(preparation_id=archive.id, plan=plan, material_version=materials.version,
                                            preparation_revision=revision)
        if request.preparation_revision != revision or metadata.get("status") == "preparing":
            error = metadata.get("last_error") or "上次出题可能中断，请确认后主动重试；外部服务可能已计费。"
            if metadata.get("status") == "preparing":
                archive.update_metadata(status="preparation_failed", preparation_stage="failed", last_error=error)
            return PrepareInterviewResponse(ok=False, preparation_id=archive.id, material_version=materials.version,
                                            preparation_revision=revision, error=error)
        revision += 1
        archive.update_metadata(status="preparing", preparation_stage="processing", preparation_revision=revision)
        archive.write_json("plan_settings.json", settings)
        try:
            plan = InterviewQuestionAgent(llm_client=LLMClient(model=model, api_key=key, base_url=base_url)).generate_plan(
                job_description=materials.job_description, resume=materials.resume,
                technical_question_count=request.technical_question_count,
                nontechnical_question_count=request.nontechnical_question_count,
                difficulty=DIFFICULTY_LABELS[request.difficulty])
            plan = validate_matches(plan, materials)
            plan.version = metadata.get("question_plan_version", 0) + 1
            for question in plan.questions:
                question.id = uuid.uuid4().hex
            archive.write_json(f"plan_v{plan.version}.json", plan)
            archive.write_json("plan.json", plan)
            archive.write_json("plan_confirmation.json", {})
            archive.write_text("evaluation_criteria.txt", "\n".join(plan.evaluation_criteria))
            archive.write_text("role_summary.txt", plan.role_summary)
            archive.update_metadata(status="prepared", preparation_stage="succeeded", title=plan.role_title or request.title,
                                    question_count=len(plan.questions), role_summary=plan.role_summary,
                                    material_version=materials.version, plan_version=materials.version,
                                    question_plan_version=plan.version,
                                    plan_fingerprint=fingerprint, prepared_at=now_iso(), last_error="")
        except Exception:
            error = "出题失败，结果可能不确定。资料已保留，请检查模型配置后主动重试。"
            archive.update_metadata(status="preparation_failed", preparation_stage="failed", last_error=error)
            return PrepareInterviewResponse(ok=False, preparation_id=archive.id, material_version=materials.version,
                                            preparation_revision=revision, error=error)
        return PrepareInterviewResponse(preparation_id=archive.id, plan=plan, material_version=materials.version,
                                        preparation_revision=revision)
