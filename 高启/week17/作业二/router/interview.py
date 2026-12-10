"""FastAPI routes for interview preparation and final evaluation."""
from fastapi import APIRouter

from models import (
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    ParseDocumentRequest,
    ParseDocumentResponse,
    PrepareInterviewRequest,
    PrepareInterviewResponse,
)
from service.documents import parse_document
from service.evaluation import evaluate_interview
from service.review import generate_review, read_review
from service.practice import create_practice
from models import PracticeRequest
from service.materials import prepare_materials, confirm_materials
from service.preflight import check_configuration
from models.http import ConfirmMaterialsRequest, MaterialResponse
from service.preparation import prepare_interview, confirm_plan
from models import ConfirmPlanRequest


router = APIRouter()


@router.get("/review")
def review_detail(session_id: str):
    return read_review(session_id)


@router.post("/practice")
def practice_question(payload: PracticeRequest):
    return create_practice(payload)


@router.post("/review")
def review_answers(payload: EvaluateInterviewRequest):
    return generate_review(payload)


@router.post("/coach")
def coach_answers(payload: EvaluateInterviewRequest):
    return generate_review(payload, "coach")


@router.post("/plan/confirm", response_model=PrepareInterviewResponse)
def plan_confirm(payload: ConfirmPlanRequest):
    return confirm_plan(payload)


@router.get("/preflight")
def preflight(requires_vision: bool = False):
    return check_configuration(requires_vision)


@router.post("/materials", response_model=MaterialResponse)
def materials(payload: PrepareInterviewRequest):
    return prepare_materials(payload)


@router.post("/materials/confirm", response_model=MaterialResponse)
def confirm(payload: ConfirmMaterialsRequest):
    return confirm_materials(payload)


@router.post("/document", response_model=ParseDocumentResponse)
def document(payload: ParseDocumentRequest):
    return parse_document(payload)


@router.post("/prepare", response_model=PrepareInterviewResponse)
def prepare(payload: PrepareInterviewRequest):
    return prepare_interview(payload)


@router.post("/extract", response_model=EvaluateInterviewResponse)
def extract_answers(payload: EvaluateInterviewRequest):
    return evaluate_interview(payload)
