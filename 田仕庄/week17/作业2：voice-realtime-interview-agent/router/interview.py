"""FastAPI routes for interview preparation and final evaluation."""
from fastapi import APIRouter, HTTPException

from models import (
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewAdviceResponse,
    ParseDocumentRequest,
    ParseDocumentResponse,
    PrepareInterviewRequest,
    PrepareInterviewResponse,
)
from service.advice import query_advice
from service.documents import parse_document
from service.evaluation import evaluate_interview
from service.preparation import prepare_interview


router = APIRouter()


@router.post("/document", response_model=ParseDocumentResponse)
def document(payload: ParseDocumentRequest):
    return parse_document(payload)


@router.post("/prepare", response_model=PrepareInterviewResponse)
def prepare(payload: PrepareInterviewRequest):
    return prepare_interview(payload)


@router.post("/extract", response_model=EvaluateInterviewResponse)
def extract_answers(payload: EvaluateInterviewRequest):
    return evaluate_interview(payload)


@router.get("/advice/{session_id}", response_model=InterviewAdviceResponse)
def interview_advice(session_id: str):
    """查询面试建议；未生成时触发一次后台生成并返回 pending。"""
    try:
        return query_advice(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
