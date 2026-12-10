"""实时评分 agent：复用最终评分标准，对截至今日的转写出一条可推送的评分快照。"""
from agent.live_interview_scorer import LiveInterviewScorer
from agent.post_interview_scoring import DIMENSION_LABELS
from models import InterviewTranscriptEntry
from tests.fakes import FakeJEVClient, default_score_by_key

TRANSCRIPT = [
    InterviewTranscriptEntry(role="assistant", text="请介绍一下你的项目。"),
    InterviewTranscriptEntry(role="user", text="我做过一个 RAG 项目，负责检索链路。"),
    InterviewTranscriptEntry(role="assistant", text="检索链路具体怎么做的？"),
    InterviewTranscriptEntry(role="user", text="用了混合检索和重排。"),
]


def make_scorer(client, api_key="dash-key"):
    return LiveInterviewScorer(
        client=client,
        api_key=api_key,
        job_description="岗位：算法工程师",
        candidate_resume="简历：三年经验",
        evaluation_criteria="岗位匹配度、专业能力",
    )


def test_score_returns_normalized_snapshot_of_current_transcript():
    client = FakeJEVClient(score_by_key=default_score_by_key())

    record = make_scorer(client).score(transcript=TRANSCRIPT, elapsed_seconds=61)

    assert record.available is True and record.partial is False and record.error == ""
    assert record.elapsed_seconds == 61 and record.turn_count == 4
    assert record.overall == 0.0 and record.model == "decision-model-test"
    assert record.request_id == "req-1" and record.latency_ms == 12
    assert [item.label for item in record.dimensions] == list(DIMENSION_LABELS.values())
    assert [item.score for item in record.dimensions] == [25.0, 50.0, 75.0, 100.0, 0.0]
    assert all(item.confidence == 0.8 for item in record.dimensions)

    request = client.requests[0]
    assert request["api_key"] == "dash-key"
    assert [entry.text for entry in request["state"].transcript] == [entry.text for entry in TRANSCRIPT]
    assert request["state"].job_description == "岗位：算法工程师"
    assert set(request["questions"]) == {"overall", *DIMENSION_LABELS.keys()}
    # 面试仍在进行中：评分指令必须说明只评截至目前的表现，并带上第几分钟。
    assert all("第 1 分钟" in item.instructions for item in request["questions"].values())
    assert all("截至目前" in item.instructions for item in request["questions"].values())


def test_score_without_api_key_reports_unavailable_without_calling_jev():
    client = FakeJEVClient(score_by_key=default_score_by_key())

    record = make_scorer(client, api_key="").score(transcript=TRANSCRIPT, elapsed_seconds=60)

    assert record.available is False and "DASHSCOPE_API_KEY" in record.error
    assert client.requests == []


def test_score_reports_jev_request_error():
    client = FakeJEVClient(error="JEV 请求失败（HTTP 500）")

    record = make_scorer(client).score(transcript=TRANSCRIPT, elapsed_seconds=60)

    assert record.available is False and record.error == "JEV 请求失败（HTTP 500）"
    assert record.dimensions == [] and record.overall is None


def test_score_marks_partial_when_a_dimension_is_missing():
    client = FakeJEVClient(missing_keys=["evidence"])

    record = make_scorer(client).score(transcript=TRANSCRIPT, elapsed_seconds=60)

    assert record.available is True and record.partial is True
    assert [item.key for item in record.dimensions] == ["job_match", "professional_skill", "structure", "communication"]
    assert "evidence" in record.error


def test_disabled_reason_names_missing_configuration():
    assert make_scorer(FakeJEVClient()).disabled_reason == ""
    missing_key = make_scorer(FakeJEVClient(), api_key="")
    assert "DASHSCOPE_API_KEY" in missing_key.disabled_reason
    missing_endpoint = make_scorer(FakeJEVClient(url="", model=""))
    assert "JEV_URL" in missing_endpoint.disabled_reason


def test_empty_transcript_is_not_scored():
    client = FakeJEVClient(score_by_key=default_score_by_key())

    record = make_scorer(client).score(transcript=[], elapsed_seconds=60)

    assert record.available is False and record.error
    assert client.requests == []
