"""面试后建议 agent：把岗位、题目、JEV 结果和转写交给 LLM，产出结构化建议。"""
from agent.post_interview_advisor import PostInterviewAdvisor
from models import (
    InterviewAdvice,
    InterviewDimensionScore,
    InterviewEvaluationReport,
    InterviewQuestion,
    InterviewQuestionResult,
    InterviewTranscriptEntry,
    QuestionAdvice,
)
from tests.fakes import FakeLLMClient

QUESTIONS = [
    InterviewQuestion(question="说说你负责的 RAG 项目", category="technical", focus="项目深度", expected_points=["检索链路", "重排策略", "效果数据"]),
    InterviewQuestion(question="为什么选混合检索", category="technical", focus="技术取舍", expected_points=["召回率", "延迟"]),
]
TRANSCRIPT = [
    InterviewTranscriptEntry(role="assistant", text="先介绍一下你负责的 RAG 项目。"),
    InterviewTranscriptEntry(role="user", text="我负责检索链路，用了混合检索，效果提升不少。"),
    InterviewTranscriptEntry(role="assistant", text="为什么选混合检索？"),
    InterviewTranscriptEntry(role="user", text="因为单路召回不够。"),
]
REPORT = InterviewEvaluationReport(
    overall_score=37.5,
    model_overall_score=40,
    dimension_scores=[InterviewDimensionScore(dimension="专业能力", score=25), InterviewDimensionScore(dimension="回答结构", score=50)],
    question_results=[
        InterviewQuestionResult(question=QUESTIONS[0].question, category="technical", status="partial", score=25),
        InterviewQuestionResult(question=QUESTIONS[1].question, category="technical", status="insufficient_evidence", score=50),
    ],
)
CANNED = InterviewAdvice(
    summary="整体有相关项目经验，但细节和结果说得不够。",
    strengths=["能说清检索链路的基本方案"],
    improvements=["补充量化结果", "解释技术取舍"],
    recommendation="下次用 STAR 结构准备项目题。",
    questions=[QuestionAdvice(index=1, answer_summary="介绍了检索链路", evidence="我负责检索链路", missing_points=["效果数据"], advice="补上召回率提升的具体数字")],
)


def test_advise_returns_structured_advice_from_llm():
    client = FakeLLMClient(output=CANNED)

    advice = PostInterviewAdvisor(llm_client=client).advise(
        job_description="岗位：算法工程师",
        resume="简历：三年 LLM 经验",
        questions=QUESTIONS,
        report=REPORT,
        transcript=TRANSCRIPT,
    )

    assert advice is CANNED
    call = client.calls[0]
    assert call["name"] == "Post Interview Advisor"
    assert call["output_type"] is InterviewAdvice


def test_advise_prompt_carries_job_questions_scores_and_transcript():
    client = FakeLLMClient(output=CANNED)

    PostInterviewAdvisor(llm_client=client).advise(
        job_description="岗位：算法工程师，负责 RAG 检索优化",
        resume="简历：三年 LLM 经验",
        questions=QUESTIONS,
        report=REPORT,
        transcript=TRANSCRIPT,
    )

    prompt = client.calls[0]["instructions"] + "\n" + client.calls[0]["prompt"]
    assert "岗位：算法工程师，负责 RAG 检索优化" in prompt
    assert "简历：三年 LLM 经验" in prompt
    # 题目清单带序号、考察点、参考要点，以及 JEV 的逐题状态与得分。
    assert "Q1" in prompt and "说说你负责的 RAG 项目" in prompt and "项目深度" in prompt and "重排策略" in prompt
    assert "部分回答" in prompt and "25" in prompt
    assert "证据不足" in prompt
    # 五维与加权分、完整转写也在输入里。
    assert "37.5" in prompt and "专业能力" in prompt
    assert "因为单路召回不够。" in prompt and "候选人" in prompt and "面试官" in prompt
    # 建议必须基于证据、不评敏感属性。
    assert "不得编造" in prompt and "敏感" in prompt
