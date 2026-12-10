"""FastAPI 服务：POST /api/chat（SSE）、GET /api/health；frontend/dist 存在时托管前端静态页。

启动（在 作业一/ 目录下）：
  uvicorn main:create_app --factory --app-dir backend --port 8001
  MOCK_MODE=1 时用假客户端，任何情况都不触网。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sse_starlette.sse import EventSourceResponse

import config
from fakes import FakeJEVClient, FakeLLMClient
from graph import build_graph
from jev_client import JEVClient
from llm_client import LLMClient
from schemas import JEVLike, LLMLike

logger = logging.getLogger("shopping_bot")

FRONTEND_DIST = config.BACKEND_DIR.parent / "frontend" / "dist"
EVENT_NAMES = ("route", "agent", "token", "error")


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=config.QUESTION_MAX_LENGTH)

    @field_validator("question", mode="before")
    @classmethod
    def _strip_question(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


def build_clients(mock: bool) -> tuple[JEVLike, LLMLike]:
    """演示模式返回假客户端；否则用 .env 的真实凭据构建客户端（缺配置时直接报错）。"""
    if mock:
        return FakeJEVClient(), FakeLLMClient()
    api_key, base_url, model = config.llm_settings()
    if not (api_key and base_url and model):
        raise RuntimeError("缺少 API_KEY / BASE_URL / BASE_MODEL，请检查 .env，或用 MOCK_MODE=1 启动")
    return (
        JEVClient(api_key=config.jev_api_key(), url=config.JEV_URL, model=config.JEV_MODEL),
        LLMClient(api_key=api_key, base_url=base_url, model=model),
    )


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


async def _chat_events(graph, question: str) -> AsyncIterator[dict[str, str]]:
    """把图的 custom 事件翻译成 SSE；无论成败都以 done 收尾。"""
    try:
        async for event in graph.astream(
            {"question": question, "decision": None, "node": "", "reply": ""},
            stream_mode="custom",
        ):
            event = dict(event)
            name = event.pop("type", None)
            if name in EVENT_NAMES:
                yield {"event": name, "data": _dump(event)}
    except Exception as exc:  # noqa: BLE001 — SSE 连接内异常以事件形式落地，不让连接悬挂
        logger.warning("chat 失败：%r", exc)
        yield {"event": "error", "data": _dump({"message": f"服务内部错误：{exc}"})}
    yield {"event": "done", "data": "{}"}


def create_app(
    *,
    mock: bool | None = None,
    jev: JEVLike | None = None,
    llm: LLMLike | None = None,
) -> FastAPI:
    """构建应用。mock 缺省读 MOCK_MODE；jev / llm 用于测试注入。"""
    if mock is None:
        mock = config.MOCK_MODE
    if jev is None or llm is None:
        jev, llm = build_clients(mock)
    graph = build_graph(jev, llm)

    app = FastAPI(title="购物客服对话机器人")
    app.state.mock = mock
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.post("/api/chat")
    async def chat(request: ChatRequest) -> EventSourceResponse:
        return EventSourceResponse(_chat_events(graph, request.question))

    @app.get("/api/health")
    async def health() -> dict[str, bool | str]:
        return {"status": "ok", "mock": app.state.mock}

    # 构建过前端（pnpm build）才挂载；API 路由已先注册，不会被静态页截获
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app
