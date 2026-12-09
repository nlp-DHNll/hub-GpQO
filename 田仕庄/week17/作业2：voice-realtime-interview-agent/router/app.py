"""Build the FastAPI application and attach all inbound routes and middleware."""
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from models import APIErrorResponse

from .access import (
    SIGN_COOKIE,
    SIGN_QUERY,
    is_api_path,
    is_authorized,
    required_sign,
    sign_matches,
)
from .history import router as history_router
from .interview import router as interview_router
from .session import router as session_router

MAX_JSON_BODY_BYTES = 32 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)


def _error_response(status_code: int, message: str, **extra):
    return JSONResponse(
        status_code=status_code,
        content=APIErrorResponse(error=message, **extra).model_dump(mode="json"),
    )


async def enforce_body_limit(request: Request, call_next):
    """拒绝无法确认长度或声明超限的 POST，避免把大请求读入内存后才校验。"""
    if request.method == "POST":
        raw_length = request.headers.get("content-length")
        if raw_length is None:
            return _error_response(411, "缺少 Content-Length 请求头")
        try:
            length = int(raw_length)
        except ValueError:
            return _error_response(400, "无效的请求长度")
        if length < 0:
            return _error_response(400, "无效的请求长度")
        if length > MAX_JSON_BODY_BYTES:
            return _error_response(413, "请求内容过大，请缩小岗位截图后重试")
    return await call_next(request)


async def enforce_access_sign(request: Request, call_next):
    """保护所有 API 请求；页面带 ?sign= 访问时写入 cookie，供后续 API 调用复用。"""
    required = required_sign()
    if required:
        query_sign = request.query_params.get(SIGN_QUERY)
        if query_sign and sign_matches(query_sign) and not sign_matches(request.cookies.get(SIGN_COOKIE)):
            response = await call_next(request)
            response.set_cookie(
                SIGN_COOKIE,
                required,
                httponly=True,
                path="/",
                samesite="strict",
            )
            return response

    if is_api_path(request.url.path) and required and not is_authorized(request):
        return _error_response(403, "无效或缺少访问口令")

    return await call_next(request)


def create_app(static_dir: str | Path | None = None) -> FastAPI:
    """Create the app, keeping route modules independent from deployment setup."""
    static_root = Path(static_dir or PROJECT_ROOT / "static").expanduser().resolve()
    app = FastAPI(
        title="Voice Interview Agent",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    if not required_sign():
        logger.warning("ACCESS_SIGN 未配置：所有接口均可直接访问，仅建议在本机使用")

    app.middleware("http")(enforce_body_limit)
    app.middleware("http")(enforce_access_sign)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(_request: Request, exc: RequestValidationError):
        message = "; ".join(item.get("msg", "请求参数无效") for item in exc.errors())
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(error=message or "请求参数无效").model_dump(mode="json"),
        )

    @app.exception_handler(ValueError)
    async def value_error(_request: Request, exc: ValueError):
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(error=str(exc)).model_dump(mode="json"),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content=APIErrorResponse(error=str(exc.detail)).model_dump(mode="json"),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        request_id = uuid.uuid4().hex[:12]
        logger.error(
            "unhandled error request_id=%s path=%s",
            request_id,
            request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=500,
            content=APIErrorResponse(
                error="服务器内部错误，请稍后重试",
                request_id=request_id,
            ).model_dump(mode="json"),
        )

    inbound_routers = APIRouter()
    inbound_routers.include_router(interview_router)
    inbound_routers.include_router(session_router)
    inbound_routers.include_router(history_router)
    app.include_router(inbound_routers, prefix="/api")
    app.include_router(inbound_routers, prefix="/voice-interview/api")

    @app.get("/", include_in_schema=False)
    def root_redirect():
        return RedirectResponse("/voice-interview/", status_code=301)

    @app.get("/voice-interview", include_in_schema=False)
    def app_prefix_redirect():
        return RedirectResponse("/voice-interview/", status_code=301)

    app.mount(
        "/voice-interview",
        StaticFiles(directory=str(static_root), html=True),
        name="voice-interview-static",
    )
    app.mount("/", StaticFiles(directory=str(static_root), html=True), name="static-root")
    return app


app = create_app()
