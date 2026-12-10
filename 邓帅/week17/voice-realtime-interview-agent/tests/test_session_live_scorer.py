"""会话装配：按配置构造实时评分器，并注入到实时面试会话。"""
import service.session as session_module
import storage.archive
from models import DuplexSessionConfig, InterviewTranscriptEntry
from tests.fakes import FakeJEVClient


def session_config():
    return DuplexSessionConfig(
        api_key="doubao-key",
        archive_id="b" * 32,
        topic="岗位：后端工程师",
        resume="简历：三年经验",
        evaluation_criteria="岗位匹配度、专业能力",
    )


def test_build_live_scorer_returns_none_without_jev_key(monkeypatch):
    monkeypatch.setattr(session_module, "jev_api_key", lambda: "")

    assert session_module.build_live_scorer(session_config()) is None


def test_build_live_scorer_passes_session_context_to_jev(monkeypatch):
    FakeJEVClient.instances.clear()
    monkeypatch.setattr(session_module, "jev_api_key", lambda: "dash-key")
    monkeypatch.setattr(session_module, "JEVClient", FakeJEVClient)
    monkeypatch.setattr(session_module, "JEV_URL", "https://jev.test/v1/systemone")
    monkeypatch.setattr(session_module, "JEV_MODEL", "decision-model-test")

    scorer = session_module.build_live_scorer(session_config())
    scorer.score(transcript=[InterviewTranscriptEntry(role="user", text="我负责检索链路。")], elapsed_seconds=60)

    client = FakeJEVClient.instances[-1]
    assert (client.url, client.model) == ("https://jev.test/v1/systemone", "decision-model-test")
    request = client.requests[0]
    assert request["api_key"] == "dash-key"
    assert request["state"].job_description == "岗位：后端工程师"
    assert request["state"].candidate_resume == "简历：三年经验"
    assert request["state"].evaluation_criteria == "岗位匹配度、专业能力"


def test_create_session_wires_live_scorer_into_agent(monkeypatch, tmp_path):
    captured = {}

    class FakeAgent:
        def __init__(self, config, *, archive, on_finished=None, live_scorer=None):
            captured["live_scorer"] = live_scorer
            captured["archive"] = archive
            self.id = config.archive_id
            self.live_scorer = live_scorer
            self.closed = session_module.threading.Event()

        def start(self):
            captured["started"] = True

    sentinel = object()
    monkeypatch.setattr(storage.archive, "ARCHIVE_ROOT", tmp_path)
    monkeypatch.setattr(session_module, "RealtimeInterviewerAgent", FakeAgent)
    monkeypatch.setattr(session_module, "build_live_scorer", lambda config: sentinel)

    session = session_module.STATE.create(session_config())
    try:
        assert captured["live_scorer"] is sentinel
        assert captured["started"] is True and captured["archive"].id == "b" * 32
        assert session.live_scorer is sentinel
    finally:
        session_module.STATE.release("b" * 32, session)
