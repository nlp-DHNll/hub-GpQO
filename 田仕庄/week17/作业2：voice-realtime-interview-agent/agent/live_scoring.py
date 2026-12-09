"""面试中的过程分策略：按累计转写周期评分，只用于后台趋势记录。

过程分不进入实时面试官提示词，也不影响通话；最终结论仍由面试结束后的完整评估生成。
"""
from models import JEVInterviewState, JEVQuestionDefinition, LiveScoreRecord
from providers.jev import JEVClient
from utils.time import now_iso

from .post_interview.scoring import DIMENSIONS, OVERALL_SCORE_CRITERIA, normalize_scores

PROCESS_SCORE_NOTE = (
    "本问题用于面试过程中的后台趋势记录，只依据 state 中截至当前时刻已出现的对话证据。"
    "候选人可能尚未被问到某些内容，请勿因信息尚未出现而直接判为最低档。"
)


def build_live_questions() -> dict[str, JEVQuestionDefinition]:
    """构造过程分所需的问题集合：五个能力维度加一个独立综合判断。"""
    questions = {
        "overall": JEVQuestionDefinition(
            type="score",
            instructions=PROCESS_SCORE_NOTE + "对候选人截至当前的整体岗位胜任度给出独立判断，仅用于趋势对照。",
            criteria=OVERALL_SCORE_CRITERIA,
        )
    }
    for key, dimension in DIMENSIONS.items():
        questions[key] = JEVQuestionDefinition(
            type="score",
            instructions=(
                PROCESS_SCORE_NOTE
                + dimension["instruction"]
                + "只依据转写中可观察到的岗位相关表现，不考虑个人敏感属性。"
            ),
            criteria=dimension["criteria"],
        )
    return questions


def _average(scores: dict[str, float]):
    values = [float(value) for value in scores.values() if value is not None]
    return round(sum(values) / len(values), 1) if values else None


def score_live_snapshot(
    *,
    client: JEVClient,
    state: JEVInterviewState,
    api_key: str,
    elapsed_seconds: float,
    turn_count: int,
) -> LiveScoreRecord:
    """评估一份累计转写快照；JEV 失败时返回带 error 的记录，不抛异常。"""
    record = LiveScoreRecord(
        ts=now_iso(),
        elapsed_seconds=round(float(elapsed_seconds), 1),
        turn_count=int(turn_count),
    )
    payload, error = client.request(state=state, questions=build_live_questions(), api_key=api_key)
    if error:
        record.error = error
        return record

    normalized = normalize_scores(payload.answers)
    record.scores = {key: item.score for key, item in normalized.items() if key in DIMENSIONS}
    record.confidences = {key: item.confidence for key, item in normalized.items() if key in DIMENSIONS}
    overall = normalized.get("overall")
    record.overall = overall.score if overall else None
    record.average = _average(record.scores)
    record.model = payload.model
    record.request_id = payload.request_id
    record.latency_ms = payload.latency_ms
    if not record.scores:
        record.error = "JEV 未返回五维过程分"
    return record


__all__ = ["build_live_questions", "score_live_snapshot"]
