"""二次开发：从准备、通话归档、分钟级过程分、评估到建议与复盘脚本的端到端链路。

实时语音上游与两个模型都以桩替代，其余环节（归档、状态流转、HTTP 接口、Skill 脚本）走真实代码。
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.live_scoring import score_live_snapshot
from agent.realtime.interviewer import RealtimeInterviewerAgent
from config import ENV
from models import (
    CreateVoiceSessionRequest,
    InterviewAdvice,
    InterviewPlan,
    InterviewQuestion,
    JEVInterviewState,
    JEVNormalizedScore,
    JEVRawAnswer,
    JEVResponse,
    JEVResult,
    PrepareInterviewRequest,
)
from router import app as app_module
from service import advice as advice_service
from service import evaluation as evaluation_service
from service import preparation as preparation_service
from service import session_creation
from service.session_registry import STATE
from storage import archive as archive_module

REPO_ROOT = Path(__file__).resolve().parents[1]


def _plan() -> InterviewPlan:
    return InterviewPlan(
        role_title="后端工程师",
        role_summary="负责订单与交易服务",
        evaluation_criteria=["项目事实证据", "技术深度"],
        questions=[
            InterviewQuestion(
                question="介绍一个你做过的项目",
                category="technical",
                focus="项目实现与取舍",
                expected_points=["个人职责", "结果指标"],
            ),
            InterviewQuestion(
                question="如何设计一个限流方案",
                category="technical",
                focus="技术方案",
                expected_points=["算法选择", "参数依据"],
            ),
            InterviewQuestion(
                question="为什么想换工作",
                category="non_technical",
                focus="职业动机",
                expected_points=["职业规划"],
            ),
        ],
    )


class _FakeQuestionAgent:
    def __init__(self, **_kwargs):
        pass

    def generate_plan(self, **_kwargs):
        return _plan()


class _FakeJevClient:
    def __init__(self, bands):
        self.bands = bands

    def request(self, **_kwargs):
        return JEVResponse(
            answers={
                key: JEVRawAnswer(type="score", score=value, confidence=0.9)
                for key, value in self.bands.items()
            },
            model="jev-test",
            request_id="req-e2e",
            latency_ms=90,
        ), ""


class _FakeEvaluator:
    def evaluate(self, *, state, questions):
        assert questions, "评估必须拿到题目计划"
        return JEVResult(
            available=True,
            scores={
                "job_match": JEVNormalizedScore(score=80),
                "q1": JEVNormalizedScore(score=70),
                "q2": JEVNormalizedScore(score=75),
                "q3": JEVNormalizedScore(score=65),
            },
        )


class _FakeAdvisor:
    def __init__(self):
        self.calls = 0

    def generate_advice(self, **kwargs):
        self.calls += 1
        assert kwargs["report"].live_trend, "建议生成必须能看到过程分趋势"
        return InterviewAdvice(
            available=True,
            summary="先把项目讲成问题-方案-取舍-结果，再补量化指标。",
            generated_at="2026-12-07T00:10:00Z",
        )


def test_secondary_development_full_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)

    # 1. 准备面试：模型以桩替代，其余走真实归档与状态流转。
    monkeypatch.setattr(preparation_service, "InterviewQuestionAgent", _FakeQuestionAgent)
    monkeypatch.setattr(preparation_service, "LLMClient", lambda **_kwargs: object())
    monkeypatch.setattr(preparation_service, "openai_env", lambda: ("key", "", "model"))
    prepared = preparation_service.prepare_interview(PrepareInterviewRequest(
        job_description="后端工程师，负责订单与交易服务",
        resume="五年后端经验，负责订单服务拆分",
        technical_question_count=2,
        nontechnical_question_count=1,
        difficulty="medium",
    ))
    session_id = prepared.preparation_id
    archive = archive_module.SessionArchive(session_id)
    metadata = archive.read_json("metadata.json", {}) or {}
    assert metadata["status"] == "prepared"
    assert len(prepared.plan.questions) == 3
    assert (archive.path / "plan.json").is_file()

    # 2. 创建会话：跳过上游连接，保留真实的配置落盘与 agent 初始化。
    monkeypatch.setattr(RealtimeInterviewerAgent, "start", lambda self: None)
    created = session_creation.create_voice_session(CreateVoiceSessionRequest(
        api_key="test-key",
        archive_id=session_id,
        topic="后端工程师",
        title="后端模拟面试",
        resume="五年后端经验",
        evaluation_criteria="\n".join(prepared.plan.evaluation_criteria),
        questions=[item.model_dump(mode="json") for item in prepared.plan.questions],
    ))
    session = STATE.get(created.session_id)
    assert session is not None
    assert (archive.path / "session_config.json").is_file()

    # 3. 模拟通话转写，并用真实的 score_live_snapshot 生成两条过程分。
    session._record_transcript("assistant", "请先介绍一下你负责的项目。")
    session._record_transcript("user", "我负责订单服务拆分，把下单链路独立出来。")
    first = score_live_snapshot(
        client=_FakeJevClient({"job_match": 3, "professional_skill": 3, "evidence": 2, "structure": 2, "communication": 4, "overall": 3}),
        state=JEVInterviewState(transcript=session.transcript_snapshot()),
        api_key="test-key",
        elapsed_seconds=60,
        turn_count=len(session.transcript_snapshot()),
    )
    session.archive.append_jsonl("live_scores.jsonl", first.model_dump(mode="json"))
    session._record_transcript("user", "当时用异步队列削峰，接口耗时从 800ms 降到 220ms。")
    second = score_live_snapshot(
        client=_FakeJevClient({"job_match": 4, "professional_skill": 3, "evidence": 4, "structure": 3, "communication": 4, "overall": 4}),
        state=JEVInterviewState(transcript=session.transcript_snapshot()),
        api_key="test-key",
        elapsed_seconds=120,
        turn_count=len(session.transcript_snapshot()),
    )
    session.archive.append_jsonl("live_scores.jsonl", second.model_dump(mode="json"))
    assert first.average == 70.0
    assert second.average == 90.0
    assert len(archive.read_jsonl("live_scores.jsonl")) == 2

    # 4. 结束通话：复刻 _run 的终态写入。
    session.closed.set()
    session.archive.update_metadata(
        status="completed",
        ended_at="2026-12-07T00:05:00Z",
        close_reason="client",
        duration_seconds=300.0,
        turn_count=len(session.transcript_snapshot()),
    )
    STATE.release(session.id)

    # 5. 评分与建议：模型以桩替代，走真实 HTTP 接口与归档链路。
    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "test-key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _FakeEvaluator())
    advisor = _FakeAdvisor()
    monkeypatch.setattr(advice_service, "_advisor", lambda: advisor)
    monkeypatch.setattr(advice_service, "openai_env", lambda: ("key", "", "model"))
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")
    client = TestClient(app_module.app)

    extracted = client.post("/api/extract", json={"session_id": session_id})
    assert extracted.status_code == 200, extracted.text
    answers = extracted.json()["answers"]
    assert answers["overall_score"] == 80.0
    assert [point["elapsed_seconds"] for point in answers["live_trend"]] == [60.0, 120.0]

    deadline = time.time() + 5
    polled = None
    while time.time() < deadline:
        polled = client.get(f"/api/advice/{session_id}")
        assert polled.status_code == 200, polled.text
        if polled.json()["status"] == "completed":
            break
        time.sleep(0.05)
    else:
        pytest.fail("建议未在 5 秒内生成")

    assert polled.json()["advice"]["summary"] == "先把项目讲成问题-方案-取舍-结果，再补量化指标。"
    assert advisor.calls == 1

    # 6. 历史详情、归档文件与摘要保持一致。
    detail = client.get(f"/api/history/{session_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["metadata"]["status"] == "completed"
    assert [point["elapsed_seconds"] for point in body["report"]["live_trend"]] == [60.0, 120.0]
    assert body["advice"]["summary"] == "先把项目讲成问题-方案-取舍-结果，再补量化指标。"
    assert client.get("/api/history").json()["items"]

    for name in (
        "metadata.json",
        "plan.json",
        "session_config.json",
        "transcript.json",
        "live_scores.jsonl",
        "report.json",
        "advice.json",
        "summary.md",
    ):
        assert (archive.path / name).is_file(), name

    summary = (archive.path / "summary.md").read_text(encoding="utf-8")
    assert "过程分趋势" in summary
    assert "五维加权分：80" in summary

    # 7. 归档复盘 Skill 在真实归档上可直接运行。
    env = {**os.environ, "DATA_DIR": str(tmp_path), "PYTHONIOENCODING": "utf-8"}
    env.pop("VOICE_INTERVIEW_REPO", None)
    report_script = REPO_ROOT / "skills" / "voice-interview" / "scripts" / "show_report.py"
    shown = subprocess.run(
        [sys.executable, str(report_script), session_id],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert shown.returncode == 0, shown.stderr or shown.stdout
    assert "80.0" in shown.stdout
    assert "面试建议：" in shown.stdout
    assert "过程分：2 次" in shown.stdout
