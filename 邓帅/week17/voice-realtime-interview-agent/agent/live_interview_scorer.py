"""Business agent that scores an ongoing interview from the transcript so far."""
from models import (
    JEVInterviewState,
    JEVQuestionDefinition,
    LiveScoreDimension,
    LiveScoreRecord,
)
from utils.time import now_iso

from .base.jev_client import JEVClient
from .post_interview_scoring import (
    DIMENSION_LABELS,
    base_score_questions,
    normalize_scores,
)


def _live_questions(minute: int) -> dict[str, JEVQuestionDefinition]:
    """复用最终评分标准，只在指令前说明“面试未结束、仅评截至目前”。"""
    prefix = (
        f"面试仍在进行中，现在是第 {minute} 分钟。以下是截至目前的对话转写，"
        "只评估候选人已经展现的表现；证据尚少时相应降低评分和置信度，不预测后续回答。"
    )
    return {
        key: item.model_copy(update={"instructions": prefix + item.instructions})
        for key, item in base_score_questions().items()
    }


class LiveInterviewScorer:
    """Periodically score the accumulated transcript with the final report's criteria."""

    def __init__(self, *, client: JEVClient, api_key: str, job_description: str = "", candidate_resume: str = "", evaluation_criteria: str = ""):
        self._client = client
        self._api_key = api_key
        self._job_description = job_description
        self._candidate_resume = candidate_resume
        self._evaluation_criteria = evaluation_criteria

    @property
    def disabled_reason(self) -> str:
        """配置缺失时返回原因；非空表示不应再尝试实时评分。"""
        if not self._api_key:
            return "未配置 DASHSCOPE_API_KEY，实时评分不可用"
        if not self._client.url or not self._client.model:
            return "缺少 JEV_URL 或 JEV_MODEL 配置，实时评分不可用"
        return ""

    def score(self, *, transcript, elapsed_seconds) -> LiveScoreRecord:
        minute = max(1, int(elapsed_seconds) // 60)
        record = LiveScoreRecord(
            recorded_at=now_iso(),
            elapsed_seconds=int(elapsed_seconds),
            turn_count=len(transcript),
            available=False,
        )
        if self.disabled_reason:
            record.error = self.disabled_reason
            return record
        if not transcript:
            record.error = "暂无对话转写，无法实时评分"
            return record

        state = JEVInterviewState(
            job_description=self._job_description,
            candidate_resume=self._candidate_resume,
            evaluation_criteria=self._evaluation_criteria,
            transcript=transcript,
        )
        payload, error = self._client.request(state=state, questions=_live_questions(minute), api_key=self._api_key)
        if error:
            record.error = error
            return record

        scores = normalize_scores(payload.answers)
        record.dimensions = [
            LiveScoreDimension(key=key, label=label, score=scores[key].score, confidence=scores[key].confidence)
            for key, label in DIMENSION_LABELS.items()
            if key in scores
        ]
        overall = scores.get("overall")
        record.overall = overall.score if overall else None
        record.model = payload.model
        record.request_id = payload.request_id or ""
        record.latency_ms = payload.latency_ms
        missing = [key for key in (*DIMENSION_LABELS, "overall") if key not in scores]
        record.partial = bool(missing)
        record.available = bool(record.dimensions)
        if missing:
            record.error = ("缺少评分项：" + ", ".join(missing)) if record.available else "JEV 未返回可用维度评分"
        return record


__all__ = ["LiveInterviewScorer"]
