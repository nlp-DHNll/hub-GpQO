"""单题重练复制已结束面试的最终资料，不调用模型或覆盖原档案。"""
from models import ArchivedSessionConfig, InterviewPlan, InterviewQuestion, MaterialSnapshot
import re
from storage.archive import SessionArchive


def create_practice(request):
    """创建待开始的固定单题方案；语音仍由用户完成设备检查后主动启动。"""
    source = SessionArchive(request.source_session_id)
    with source.exclusive():
        metadata = source.read_json("metadata.json", {})
        config = source.read_json("session_config.json", model_type=ArchivedSessionConfig)
        if metadata.get("status") not in {"completed", "failed"} or not config:
            raise ValueError("请选择已结束且有最终题目的面试")
        questions = [q.model_copy(update={"id": q.id or f"q{i}"}) if isinstance(q, InterviewQuestion) else
                     InterviewQuestion(id=f"q{i}", question=q, category="technical", focus="", expected_points=[])
                     for i, q in enumerate(config.questions, 1)]
        matches = [q for q in questions if q.id == request.question_id]
        # 旧报告没有 question_id，前端只能按最终题目顺序发 qN；来源仍保存真实 ID。
        if not matches and re.fullmatch(r"q[1-9]\d*", request.question_id):
            index = int(request.question_id[1:]) - 1
            matches = questions[index:index + 1]
        if len(matches) != 1:
            raise ValueError("题目 ID 不存在或重复")
        job, resume = source.read_text("job_description.txt"), source.read_text("resume.txt")
        if not job.strip() or not resume.strip():
            raise ValueError("原档案缺少岗位或简历正文，不能直接重练")
        question = matches[0]
        settings = source.read_json("plan_settings.json", {})
        origin = {"source_session_id": source.id, "source_question_id": question.id,
                  "source_plan_version": config.plan_version}
        target = SessionArchive.create(metadata={"status": "prepared", "title": "单题重练 · " + config.title,
            "mode": "practice", "assessment_scope": "single_question", "material_version": 1,
            "plan_version": 1, "question_plan_version": 1, "question_count": 1, "practice_source": origin})
        plan = InterviewPlan(role_title=config.title, role_summary=source.read_text("role_summary.txt"),
                             questions=[question], evaluation_criteria=config.evaluation_criteria.splitlines(), version=1)
        target.write_json("practice.json", origin)
        target.write_json("materials.json", MaterialSnapshot(version=1, job_description=job, resume=resume, confirmed=True, status="ready"))
        target.write_json("plan.json", plan)
        target.write_json("plan_confirmation.json", {"material_version": 1, "plan_version": 1,
                          "mode": "practice", "max_followups": config.max_followups})
        target.write_json("plan_settings.json", {"difficulty": settings.get("difficulty"),
            "technical_question_count": int(question.category == "technical"),
            "nontechnical_question_count": int(question.category == "non_technical")})
        target.write_text("job_description.txt", job)
        target.write_text("resume.txt", resume)
        target.write_text("evaluation_criteria.txt", config.evaluation_criteria)
        target.write_text("role_summary.txt", plan.role_summary)
        return {"ok": True, **target.detail()}
