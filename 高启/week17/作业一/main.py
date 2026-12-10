"""购物客服命令行，可交互聊天或通过 --ask 处理单个问题。"""

import argparse
import json
import sys
from collections import deque

import httpx
from dotenv import dotenv_values
from openai import APIError

from agents import aftersales, logistics, presales, returns
from deepseek_client import ROOT, build_model
from router import build_router


def load_config():
    """仅从本项目的 .env 读取服务配置，避免混用其他项目的密钥。"""
    config = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    required = ("DASHSCOPE_API_KEY", "DECISION_API_URL", "DECISION_MODEL",
                "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL")
    missing = [key for key in required if not (config.get(key) or "").strip()]
    if missing:
        raise ValueError("请从 .env.example 创建 .env 并填写：" + "、".join(missing))
    return config


def build_agents(model, data):
    """四个独立 Agent 共用一个 DeepSeek 模型和各自的角色提示。"""
    return {
        "售前": presales.build(model, data),
        "售后": aftersales.build(model, data),
        "物流": logistics.build(model),
        "退换货": returns.build(model, data),
    }


def shopping_reply(label, question, history, agents, orders):
    """只向选中的 Agent 提供近期问答及其职责需要的数据。"""
    messages = []
    for turn in history:
        messages.extend([("user", turn["问题"]), ("assistant", turn["回复"])])
    if label == "物流":
        record, clarification = logistics.lookup(question, history, orders)
        if clarification:
            return clarification
        question += "\n本次查询的演示订单：" + json.dumps(record, ensure_ascii=False)
    messages.append(("user", question))
    try:
        result = agents[label].invoke({"messages": messages})
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        detail = f"HTTP {status}" if status else type(exc).__name__
        raise RuntimeError(f"DeepSeek 生成回复失败（{detail}）") from exc
    reply = result["messages"][-1].text.strip()
    if not reply:
        raise RuntimeError("DeepSeek 未返回正文")
    return reply


def answer_turn(question, history, router, agents, orders):
    """仅在整轮成功后更新历史，显示概率但不以概率阈值过滤。"""
    label, probability = router.invoke({"近期问答": list(history), "当前问题": question})
    if label == "非购物":
        reply = output = "不知道"
    else:
        reply = shopping_reply(label, question, history, agents, orders)
        output = f"[{label} Agent | 意图概率 {probability:.1%}] {reply}"
    history.append({"问题": question, "意图": label, "回复": reply})
    return output


def chat_loop(router, agents, orders):
    """交互时保留最近三轮，接口失败后可在原会话中手动重试。"""
    history = deque(maxlen=3)
    print("购物客服已启动。输入问题，或输入 exit 退出。")
    while True:
        try:
            question = input("你：").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if question.lower() == "exit":
            return
        if question:
            try:
                print(answer_turn(question, history, router, agents, orders))
            except RuntimeError as exc:
                print(f"{exc}。本轮未记录，可重新提问。", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ask", help="单轮提问并退出，便于验证云端配置")
    args = parser.parse_args()
    if args.ask is not None and not args.ask.strip():
        parser.error("问题不能为空")
    try:
        config = load_config()
        data = json.loads((ROOT / "demo_data.json").read_text(encoding="utf-8"))
        agents = build_agents(build_model(config), data)
        # 千问请求默认直连，避免系统代理导致连接超时；需要代理时可显式启用。
        trust_env = (config.get("DECISION_TRUST_ENV") or "false").lower() == "true"
        with httpx.Client(timeout=30, trust_env=trust_env) as client:
            router = build_router(config, client)
            if args.ask is None:
                chat_loop(router, agents, data["orders"])
            else:
                print(answer_turn(args.ask.strip(), deque(maxlen=3), router, agents, data["orders"]))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
