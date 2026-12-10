"""Business agent for the two-stage post-interview JEV evaluation."""
from typing import Any

from models import JEVInterviewQuestion, JEVResult, JEVStageResult

from .base.jev_client import JEVClient
from .post_interview_scoring import DIMENSION_LABELS, score_interview
from .post_interview_status import judge_answer_statuses


def _normalize_questions(questions: list[Any]) -> list[JEVInterviewQuestion]:
    normalized = []
    for index, source in enumerate(questions or [], 1):
        if hasattr(source, "model_dump"):
            source = source.model_dump(mode="python")
        if isinstance(source, dict):
            question = str(source.get("question") or "").strip()
            focus = str(source.get("focus") or "").strip()
            expected_points = [str(point) for point in source.get("expected_points", []) if point]
        else:
            question, focus, expected_points = str(source).strip(), "", []
        if question:
            normalized.append(JEVInterviewQuestion(
                index=index,
                question=question,
                focus=focus,
                expected_points=expected_points,
            ))
    return normalized


class PostInterviewEvaluator:
    """Classify answer coverage, score evidence, and preserve partial JEV results."""

    def __init__(self, *, client: JEVClient, api_key: str):
        self._client = client
        self._api_key = api_key

    def evaluate(self, *, state, questions, cached_stages=None, retry_failed=False, save_stage=None, single_question=False) -> JEVResult:
        """复用成功阶段；失败只在显式重试时调用，阶段快照由服务层持久化。"""
        stages = cached_stages if cached_stages is not None else {}
        normalized_questions = _normalize_questions(questions)

        def run_stage(name, operation, invalidate=False):
            previous = stages.get(name)
            if previous and not invalidate and (previous["status"] == "succeeded" or not retry_failed):
                result = JEVStageResult.model_validate(previous.get("result") or {})
                if previous["status"] == "processing":
                    result.errors.append("上次请求中断，结果不确定，请主动重试；外部服务可能已经计费")
                    stages[name] = {"status": "failed", "result": result.model_dump(mode="json")}
                    if save_stage:
                        save_stage()
                return result
            stages[name] = {"status": "processing", "result": previous.get("result") if previous and not invalidate else None}
            if save_stage:
                save_stage()
            try:
                result = operation() if self._api_key else JEVStageResult(errors=["未配置 DASHSCOPE_API_KEY"], aborted=True)
            except Exception:
                result = JEVStageResult(errors=["评估请求异常，结果不确定，请检查服务后主动重试"], aborted=True)
            if previous and not invalidate and result.errors:
                # 同一输入的部分成功结果仍然有效，新的失败不能把这些结果擦除。
                old = JEVStageResult.model_validate(previous.get("result") or {})
                result.answer_statuses = {**old.answer_statuses, **result.answer_statuses}
                result.scores = {**old.scores, **result.scores}
            state_label = "succeeded" if not result.errors else ("partial" if result.scores or result.answer_statuses else "failed")
            stages[name] = {"status": state_label, "result": result.model_dump(mode="json")}
            if name == "status" and "score" in stages:
                old = JEVStageResult.model_validate((previous or {}).get("result") or {})
                if ({key: item.status for key, item in old.answer_statuses.items()} !=
                        {key: item.status for key, item in result.answer_statuses.items()}):
                    # 与新状态在同一快照写入，进程中断也不能复用旧评分。
                    stages["score"] = {"status": "failed", "result": {
                        "errors": ["回答状态已变化，评分需要重新计算"], "aborted": True}}
            if save_stage:
                save_stage()
            return result

        previous_status = JEVStageResult.model_validate((stages.get("status") or {}).get("result") or {})
        status_stage = run_stage("status", lambda: judge_answer_statuses(
            client=self._client,
            state=state,
            questions=normalized_questions,
            api_key=self._api_key,
        ))
        status_changed = ({key: item.status for key, item in previous_status.answer_statuses.items()} !=
                          {key: item.status for key, item in status_stage.answer_statuses.items()})
        score_stage = run_stage("score", lambda: score_interview(
            client=self._client,
            state=state,
            questions=normalized_questions,
            statuses=status_stage.answer_statuses,
            api_key=self._api_key,
            single_question=single_question,
        ), invalidate=status_changed)
        errors = status_stage.errors + score_stage.errors

        if single_question:
            # 未问/未回答允许无分数；专项练习不请求五维和整场综合分。
            return JEVResult(available=bool(status_stage.answer_statuses) and not score_stage.aborted,
                partial=bool(errors), model=score_stage.model or status_stage.model or self._client.model,
                scores=score_stage.scores, answer_statuses=status_stage.answer_statuses,
                error="; ".join(errors), request_ids=status_stage.request_ids + score_stage.request_ids)

        if score_stage.aborted and not score_stage.scores:
            result = JEVResult(
                available=False,
                partial=bool(status_stage.errors),
                answer_statuses=status_stage.answer_statuses,
                error="; ".join(errors),
            )
        else:
            request_ids = status_stage.request_ids + score_stage.request_ids
            latencies = status_stage.latencies + score_stage.latencies
            expected_dimensions = set(DIMENSION_LABELS)
            available_dimensions = expected_dimensions.intersection(score_stage.scores)
            if available_dimensions and "overall" not in score_stage.scores:
                errors.append("JEV 未返回独立综合分，该项仅用于与程序加权分交叉验证")
            result = JEVResult(
                available=bool(available_dimensions),
                partial=bool(errors) or available_dimensions != expected_dimensions or "overall" not in score_stage.scores,
                model=score_stage.model or status_stage.model or self._client.model,
                request_id=request_ids[0] if request_ids else "",
                request_ids=request_ids,
                scores=score_stage.scores,
                answer_statuses=status_stage.answer_statuses,
                latency_ms=sum(latencies) if latencies else None,
                error="; ".join(errors) if errors else ("JEV 未返回可用维度评分" if not available_dimensions else ""),
            )
        return result


__all__ = ["DIMENSION_LABELS", "PostInterviewEvaluator"]
