"""最终评分阶段：基础评分项可复用，逐题评分与错误处理不回归。"""
from agent.post_interview_scoring import (
    DIMENSIONS,
    base_score_questions,
    score_interview,
)
from models import JEVInterviewQuestion, JEVNormalizedAnswerStatus
from tests.fakes import FakeJEVClient, default_score_by_key

QUESTIONS = [
    JEVInterviewQuestion(index=1, question="说说你的项目", focus="项目深度", expected_points=["实现", "结果"]),
    JEVInterviewQuestion(index=2, question="为什么选 A 方案", focus="技术取舍"),
    JEVInterviewQuestion(index=3, question="未问到的题", focus="沟通"),
]


def test_base_score_questions_cover_overall_and_five_dimensions():
    questions = base_score_questions()

    assert set(questions) == {"overall", *DIMENSIONS.keys()}
    assert all(item.type == "score" for item in questions.values())
    assert all(len(item.criteria) == 5 for item in questions.values())
    assert questions["job_match"].instructions.startswith(DIMENSIONS["job_match"]["instruction"])


def test_score_interview_normalizes_scores_and_skips_not_asked():
    client = FakeJEVClient(score_by_key=default_score_by_key())
    statuses = {"q3": JEVNormalizedAnswerStatus(status="not_asked")}

    result = score_interview(
        client=client,
        state={"transcript": []},
        questions=QUESTIONS,
        statuses=statuses,
        api_key="k",
    )

    assert result.aborted is False and result.errors == []
    # 0-4 档期望分归一化到 0-100：q1 原始 1 档 -> 25，structure 原始 4 档 -> 100。
    assert result.scores["q1"].score == 25.0
    assert result.scores["overall"].score == 0.0
    assert result.scores["professional_skill"].score == 50.0
    assert result.scores["structure"].score == 100.0
    assert "q3" not in result.scores
    assert set(client.requests[0]["questions"]) == {"overall", *DIMENSIONS.keys(), "q1", "q2"}
    assert client.requests[0]["state"]["question_answer_statuses"] == {"q3": "not_asked"}


def test_score_interview_aborts_when_first_batch_fails():
    client = FakeJEVClient(error="JEV 请求失败（HTTP 500）")

    result = score_interview(client=client, state={}, questions=QUESTIONS, statuses={}, api_key="k")

    assert result.aborted is True
    assert result.scores == {}
    assert result.errors == ["JEV 请求失败（HTTP 500）"]
