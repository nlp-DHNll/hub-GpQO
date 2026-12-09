"""Deterministic fakes for offline demos and tests.

The Mock 全流程 script and the test suite share these stubs so that both exercise
the same degraded/recovered behaviours without touching external services.
"""
from agent.post_interview.advisor import PostInterviewAdvisor
from models import AdviceDraft, InterviewPlan, InterviewQuestion, JEVResponse
from service import advice as advice_service
from service import evaluation as evaluation_service
from service import preparation as preparation_service

PLAN = InterviewPlan(
    role_title="Mock 演示：后端工程师",
    role_summary="负责订单服务的设计与稳定性治理，要求具备分布式系统与性能优化经验。",
    questions=[
        InterviewQuestion(
            question="介绍一个你主导的后端项目",
            category="technical",
            focus="项目深度与个人贡献",
            expected_points=["业务背景", "个人职责", "技术取舍", "结果指标"],
        ),
        InterviewQuestion(
            question="订单服务出现超时，你会如何排查？",
            category="technical",
            focus="故障排查思路",
            expected_points=["监控指标", "调用链", "定位顺序", "止损方案"],
        ),
        InterviewQuestion(
            question="讲一次你和同事意见不一致的经历",
            category="non_technical",
            focus="协作与沟通",
            expected_points=["分歧背景", "沟通方式", "最终结果"],
        ),
    ],
    evaluation_criteria=["岗位匹配度", "专业能力", "项目事实证据", "回答结构", "表达清晰度"],
)

TRANSCRIPT = [
    {"role": "assistant", "text": "先介绍一下你主导过的后端项目。", "ts": "2026-12-07T10:00:00Z"},
    {"role": "user", "text": "我负责订单服务的拆分，把单体拆成三个服务，接口耗时从 800ms 降到 220ms。", "ts": "2026-12-07T10:00:40Z"},
    {"role": "assistant", "text": "订单服务超时你会怎么排查？", "ts": "2026-12-07T10:01:30Z"},
    {"role": "user", "text": "先看监控和调用链，再看数据库慢查询，最后按影响面决定是否降级。", "ts": "2026-12-07T10:02:10Z"},
]

ADVICE_DRAFT = AdviceDraft(
    summary="整体表达清楚，项目有量化结果，故障排查有基本顺序；主要问题是技术取舍讲得偏少，协作题的冲突处理缺少结果。",
    strengths=["订单服务拆分给出了 800ms 到 220ms 的量化结果", "故障排查顺序清晰，提到监控与调用链"],
    improvements=[
        {
            "dimension": "项目事实证据",
            "issue": "拆分方案只讲结果，没有说明为什么这样拆",
            "action": "补充拆分依据与备选方案对比",
            "example": "我们按写入频率拆，而不是按团队边界拆。",
        },
        {
            "dimension": "回答结构",
            "issue": "协作题停在沟通过程，没有说结论和影响",
            "action": "用背景-分歧-处理-结果四段收尾",
            "example": "最后我们采用灰度方案，上线后回滚率下降一半。",
        },
    ],
    question_advices=[
        {
            "index": 1,
            "question": "介绍一个你主导的后端项目",
            "diagnosis": "有业务背景和结果，但个人职责与技术取舍不够具体。",
            "missing_points": ["拆分依据", "备选方案", "个人负责的边界"],
            "suggested_answer": "我负责订单服务的拆分，按写入频率把订单、库存、支付拆开，先灰度再全量，接口耗时从 800ms 降到 220ms。",
            "improvement": "补一句为什么这么拆，以及放弃了什么方案。",
        },
        {
            "index": 2,
            "question": "订单服务出现超时，你会如何排查？",
            "diagnosis": "排查顺序正确，但缺少具体指标和止损判断标准。",
            "missing_points": ["关键监控指标", "止损阈值"],
            "suggested_answer": "先看 P99 和错误率确认影响面，再用调用链定位慢在数据库还是下游，超过阈值先限流降级，再回查慢查询。",
            "improvement": "给一个明确的止损阈值。",
        },
        {
            "index": 3,
            "question": "讲一次你和同事意见不一致的经历",
            "diagnosis": "说明了沟通方式，但没有讲最终采用哪种方案以及结果。",
            "missing_points": ["最终决策", "结果数据"],
            "suggested_answer": "我和同事在拆库方案上有分歧，我用一周的压测数据对比两种方案，最后采用灰度拆分，上线后回滚率下降一半。",
            "improvement": "用数据结束分歧，并补上结果。",
        },
    ],
    action_plan=[
        {
            "priority": "high",
            "title": "重写项目介绍",
            "detail": "按背景-职责-取舍-结果四段式组织",
            "practice": "录音 90 秒复述第一题",
        },
        {
            "priority": "medium",
            "title": "补充协作题结果",
            "detail": "每个协作故事都要有最终决策和影响",
            "practice": "写三个故事卡片各 100 字",
        },
    ],
    evidence_notes=["接口耗时从 800ms 降到 220ms"],
)

SCORE_BY_KEY = {
    "overall": 3.6,
    "job_match": 3.8,
    "professional_skill": 3.7,
    "evidence": 3.2,
    "structure": 3.5,
    "communication": 3.9,
    "q1": 3.6,
    "q2": 3.4,
    "q3": 3.0,
}
STATUS_BY_KEY = {"q1": "answered", "q2": "partial", "q3": "answered"}


class FakeLLM:
    """替代 Agents SDK：按输出类型返回固定结构化结果，可按调用序号注入失败。"""

    model = "mock-gpt"

    def __init__(self, fail_on=()):
        self.calls = 0
        self.fail_on = set(fail_on)

    def run_structured(self, *, name, instructions, output_type, prompt="", input_content=None):
        self.calls += 1
        if self.calls in self.fail_on:
            raise RuntimeError("Mock 语言模型调用失败")
        if output_type is InterviewPlan:
            return PLAN
        if output_type is AdviceDraft:
            return ADVICE_DRAFT
        raise AssertionError(f"未预期的结构化输出类型：{output_type}")


class FakeJEV:
    """替代 JEV：按问题类型返回选择或评分，并支持指定调用序号失败。"""

    def __init__(self, fail_on=()):
        self.calls = 0
        self.fail_on = set(fail_on)

    def request(self, *, state, questions, api_key):
        self.calls += 1
        if self.calls in self.fail_on:
            return None, "JEV 请求失败（HTTP 503）"
        answers = {}
        for key, definition in questions.items():
            if definition.type == "choice":
                answers[key] = {
                    "type": "choice",
                    "choice": STATUS_BY_KEY.get(key, "answered"),
                    "confidence": 0.9,
                }
            else:
                answers[key] = {
                    "type": "score",
                    "score": SCORE_BY_KEY.get(key, 3.0),
                    "confidence": 0.85,
                }
        return JEVResponse.model_validate({
            "answers": answers,
            "model": "mock-jev",
            "request_id": f"mock-jev-{self.calls}",
            "latency_ms": 42,
        }), ""


def install_stubs(fake_llm=None, fake_jev=None):
    """把三处外部依赖替换为假实现，供离线脚本使用；返回可观测的假实例。"""
    fake_llm = fake_llm or FakeLLM()
    fake_jev = fake_jev or FakeJEV()
    preparation_service.LLMClient = lambda **_kwargs: fake_llm
    preparation_service.openai_env = lambda: ("mock-key", "", fake_llm.model)
    evaluation_service.JEVClient = lambda **_kwargs: fake_jev
    evaluation_service.jev_api_key = lambda: "mock-key"
    # 建议生成的开关也来自 OPENAI_*，离线脚本不能依赖真实 .env。
    advice_service.openai_env = lambda: ("mock-key", "", fake_llm.model)
    advice_service._advisor = lambda: PostInterviewAdvisor(llm_client=fake_llm)
    return fake_llm, fake_jev
