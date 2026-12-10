"""创建语音会话，失败重连使用新档案，原转写保持不变。"""
from agent.realtime_interviewer_prompt import build_instructions
from config import env_api_key
from models import ArchivedSessionConfig, CreateVoiceSessionRequest, CreateVoiceSessionResponse, DuplexSessionConfig
from service.materials import require_materials
from storage.archive import SessionArchive
from .session import STATE


def _root_archive(source):
    """同一重连链共用根档案锁，避免从不同历史入口并发重建。"""
    seen = set()
    while source.id not in seen:
        seen.add(source.id)
        parent = source.read_json("metadata.json", {}).get("preparation_id")
        if not parent:
            return source
        source = SessionArchive(parent)
    raise ValueError("会话关联链异常，请检查历史档案")


def _retry_archive(source, root):
    """先确认上次接收线程已释放，再复制资料与方案到新的会话档案。"""
    metadata = source.read_json("metadata.json", {})
    last, seen = root, set()
    while last.id not in seen:
        seen.add(last.id)
        if STATE.get(last.id) is not None:
            raise ValueError("旧会话仍在释放，请稍后重试")
        state = last.read_json("metadata.json", {})
        if state.get("status") != "failed":
            raise ValueError("已经创建过新的会话，请查看历史记录")
        next_id = state.get("latest_session_id")
        if not next_id:
            break
        last = SessionArchive(next_id)
    else:
        raise ValueError("会话关联链异常，请检查历史档案")
    target = SessionArchive.create(metadata={"status": "prepared", "preparation_id": root.id})
    for name in source.list_files():
        if (name in {"materials.json", "job_description.txt", "resume.txt", "plan.json", "plan_settings.json",
                     "role_summary.txt", "evaluation_criteria.txt", "preparation_request.json", "plan_confirmation.json", "practice.json"}
                or name.startswith(("resume_original", "resume_image_", "job_screenshot_", "job_original"))):
            target.write_bytes(name, source.read_file(name))
    target.update_metadata(material_version=metadata.get("material_version", 0), plan_version=metadata.get("plan_version", 0),
                           practice_source=metadata.get("practice_source"), assessment_scope=metadata.get("assessment_scope", "full"))
    root.update_metadata(latest_session_id=target.id)
    return target


def create_voice_session(request: CreateVoiceSessionRequest) -> CreateVoiceSessionResponse:
    api_key = request.api_key.strip() or env_api_key()
    if not api_key:
        raise ValueError("请配置 DOUBAO_API_KEY")
    source = SessionArchive(request.archive_id) if request.archive_id else SessionArchive.create(metadata={"status": "prepared"})
    root = _root_archive(source)
    with root.exclusive(), source.exclusive():
        metadata = source.read_json("metadata.json", {})
        if not source.exists():
            raise ValueError("面试准备档案不存在")
        materials = None
        plan = source.read_json("plan.json", {})
        confirmation = source.read_json("plan_confirmation.json", {})
        if source.read_json("materials.json"):
            materials = require_materials(source, request.material_version)
            if metadata.get("plan_version") != materials.version:
                raise ValueError("资料已修改，请重新准备题目")
            if plan.get("version", 0) > 0:
                if (not confirmation or confirmation.get("plan_version") != plan["version"] or
                        request.plan_version != plan["version"] or confirmation.get("material_version") != materials.version):
                    raise ValueError("请先确认当前题目方案和面试模式")
        if metadata.get("status") == "failed":
            archive = _retry_archive(source, root)
        elif metadata.get("status") == "prepared":
            archive = source
        else:
            raise ValueError("该面试方案已经开始或尚未准备完成")
        topic = materials.job_description if materials else (request.topic.strip() or request.job_description.strip())
        resume = materials.resume if materials else request.resume
        plan = archive.read_json("plan.json", {})
        questions = plan.get("questions", []) if materials else request.questions
        questions = [item.model_dump() if hasattr(item, "model_dump") else item for item in questions]
        criteria = "\n".join(plan.get("evaluation_criteria", [])) if materials else request.evaluation_criteria
        title = plan.get("role_title") or request.title or "模拟面试"
        single = bool(archive.read_json("practice.json"))
        opening = "这次只练习一道题。" + questions[0]["question"] if single else request.opening
        closing = "本题练习结束，感谢你的回答，再见。" if single else request.closing
        instructions = build_instructions(topic, questions, request.agent_role, opening,
                                          closing, candidate_resume=resume, single_question=single,
                                          max_followups=confirmation.get("max_followups", 2))
        data = request.model_dump(exclude={"material_version", "plan_version"})
        settings = {"mode": confirmation.get("mode", "simulation"),
                    "assessment_scope": "single_question" if single else "full",
                    "max_followups": confirmation.get("max_followups", 2), "plan_version": plan.get("version", 0)}
        data.update(api_key=api_key, archive_id=archive.id, topic=topic, resume=resume, title=title,
                    questions=questions, evaluation_criteria=criteria, instructions=instructions, opening=opening, closing=closing, **settings)
        config = DuplexSessionConfig.model_validate(data)
        archive.write_text("job_description.txt", topic)
        archive.write_text("resume.txt", resume)
        archive.write_text("evaluation_criteria.txt", criteria)
        archive.write_json("session_config.json", ArchivedSessionConfig(title=title, questions=questions, evaluation_criteria=criteria, **settings))
        archive.update_metadata(status="starting", connection_stage="processing", title=title, question_count=len(questions),
                                mode=settings["mode"], assessment_scope=settings["assessment_scope"],
                                max_followups=settings["max_followups"], question_plan_version=settings["plan_version"])
        try:
            session = STATE.create(config)
        except Exception:
            archive.update_metadata(status="failed", connection_stage="failed", last_error="语音连接启动失败")
            raise
        return CreateVoiceSessionResponse(session_id=session.id, has_env_key=bool(env_api_key()))
