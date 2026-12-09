"""面试后建议 Agent：把归档资料转成结构化的改进建议。"""
from models import AdviceDraft, InterviewAdvice
from providers.llm import LLMClient
from utils.time import now_iso

from .advice_prompt import ADVICE_DISCLAIMER, build_advice_input, build_advice_instructions


class PostInterviewAdvisor:
    """Generate coaching advice for one archived interview."""

    def __init__(self, *, llm_client: LLMClient):
        self._llm_client = llm_client

    def generate_advice(
        self,
        *,
        job_description: str = "",
        role_summary: str = "",
        resume: str = "",
        evaluation_criteria: str = "",
        questions=(),
        transcript=(),
        report=None,
        live_trend=None,
    ) -> InterviewAdvice:
        """Run one structured advice task and attach system metadata."""
        draft = self._llm_client.run_structured(
            name="post_interview_advisor",
            instructions=build_advice_instructions(),
            output_type=AdviceDraft,
            prompt=build_advice_input(
                job_description=job_description,
                role_summary=role_summary,
                resume=resume,
                evaluation_criteria=evaluation_criteria,
                questions=questions,
                transcript=transcript,
                report=report,
                live_trend=live_trend,
            ),
        )
        if not isinstance(draft, AdviceDraft):
            draft = AdviceDraft.model_validate(draft)
        return InterviewAdvice.from_draft(
            draft,
            model=self._llm_client.model,
            generated_at=now_iso(),
            disclaimer=ADVICE_DISCLAIMER,
        )


__all__ = ["PostInterviewAdvisor"]
