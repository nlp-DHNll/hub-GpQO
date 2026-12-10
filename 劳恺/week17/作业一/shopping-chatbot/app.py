import os
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from classifier.intent_classifier import IntentClassifier
from router.agent_router import AgentRouter

load_dotenv()

app = FastAPI(title="Shopping Multi-Agent Chatbot", version="0.1.0")
classifier = IntentClassifier()
router = AgentRouter()

class ChatRequest(BaseModel):
    message: str

class ChatResponse(BaseModel):
    reply: str
    is_shopping: bool
    category: str
    agent: str

@app.get("/", response_class=HTMLResponse)
async def index():
    return open("static/index.html", encoding="utf-8").read()

@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    message = req.message.strip()
    if not message:
        return ChatResponse(
            reply="请输入你的问题。", is_shopping=False,
            category="other", agent="none"
        )

    result = await classifier.classify(message)
    if not result.is_shopping:
        return ChatResponse(
            reply="抱歉，我目前只能回答购物相关的问题。",
            is_shopping=False, category="other", agent="none"
        )

    if result.category == "other":
        return ChatResponse(
            reply="这个购物问题暂时无法准确分类。请补充一下你想咨询的是商品购买、售后服务、物流配送，还是退换货？",
            is_shopping=True, category="other", agent="none"
        )

    reply = await router.dispatch(result.category, message)
    return ChatResponse(
        reply=reply, is_shopping=True,
        category=result.category, agent=result.category
    )

app.mount("/static", StaticFiles(directory="static"), name="static")
