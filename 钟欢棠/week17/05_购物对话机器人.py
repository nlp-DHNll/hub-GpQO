"""作业1：基于阿里云百炼 Jev 决策模型的购物客服机器人。

流程：
1. Jev 一次请求同时判断「是否与购物相关」和「售前 / 售后 / 物流 / 退换货」类别。
2. 非购物问题直接回答「不知道」，不调用生成模型。
3. 购物问题按类别交给独立的领域 Agent，每个 Agent 自带处理规范工具。

依赖安装：
    pip install -U langchain langchain-openai python-dotenv

配置（脚本同目录 .env，或系统环境变量）：
    DASHSCOPE_API_KEY   Jev 决策模型密钥
    JEV_URL             Jev 兼容接口地址，默认 cn-beijing 节点
    JEV_MODEL           默认 decision-model-preview
    OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL   领域 Agent 使用的聊天模型

运行：
    python 05_购物对话机器人.py              # 交互式对话
    python 05_购物对话机器人.py --demo       # 跑内置演示用例
    python 05_购物对话机器人.py -q "我的快递到哪了"
"""

import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_openai import ChatOpenAI


PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

JEV_URL = os.getenv("JEV_URL", "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone")
DECISION_MODEL = os.getenv("JEV_MODEL", "decision-model-preview")
CHAT_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.5")
SHOPPING_THRESHOLD = float(os.getenv("SHOPPING_THRESHOLD", "0.5"))

CATEGORY_LABELS = {
    "presale": "售前",
    "aftersale": "售后",
    "logistics": "物流",
    "returns": "退换货",
    "other": "其他",
}

DEMO_QUESTIONS = [
    "这款耳机降噪效果怎么样？有优惠吗？",
    "收到的咖啡机漏水，开机就报错，怎么办？",
    "我的订单显示已发货，三天了还没收到，能帮我查一下吗？",
    "衣服尺码不合适，想换成大一码，需要怎么操作？",
    "帮我写一首关于夏天的诗。",
]


@tool
def get_presale_playbook() -> str:
    """读取售前咨询的示例处理规范。"""
    return (
        "示例规范：先确认用户关注的具体商品、型号、预算和使用场景；只讲解商品通用信息与选购思路。"
        "未接入商品系统时，不要编造库存、实时价格、优惠券或发货时效，也不要保证某个商品一定适合用户。"
    )


@tool
def get_aftersale_playbook() -> str:
    """读取售后问题的示例处理规范。"""
    return (
        "示例规范：先询问订单号、购买时间、故障现象和是否已按说明排查；给出安全、低风险的排查步骤。"
        "不要声称已经查询订单、远程诊断或完成维修；涉及付费维修前说明需要官方渠道确认。"
    )


@tool
def get_logistics_playbook() -> str:
    """读取物流查询的示例处理规范。"""
    return (
        "示例规范：请用户提供订单号或收件信息后四位，说明正常查询流程与可能的延误原因。"
        "未连接物流系统时，不要编造运单号、当前位置或预计送达时间，也不要承诺一定送达。"
    )


@tool
def get_returns_playbook() -> str:
    """读取退换货的示例处理规范。"""
    return (
        "示例规范：先确认订单号、商品状态、购买时间和希望退货还是换货；说明需要以平台公示政策为准。"
        "不要声称已提交申请、已退款或已拦截包裹，也不要自行承诺超出平台规则的例外处理。"
    )


def classify_question(question: str, api_key: str) -> dict:
    """调用 Jev 决策模型，一次返回购物相关性与业务类别。"""
    if not JEV_URL or not DECISION_MODEL:
        raise RuntimeError("请配置 JEV_URL 和 JEV_MODEL。")

    payload = {
        "model": DECISION_MODEL,
        "state": {"user_question": question},
        "questions": {
            "is_shopping": {
                "type": "noul",
                "instructions": "判断用户输入是否属于购物场景下的咨询或诉求。",
                "criteria": {
                    "true": "询问商品信息、价格优惠、购买建议、订单售后、物流进度或退换货等购物相关事项",
                    "false": "闲聊、写诗、解题、天气、新闻、编程等与购物无关的内容",
                },
            },
            "category": {
                "type": "choice",
                "instructions": "购物问题应交给哪个客服团队处理？非购物问题选 other。",
                "criteria": {
                    "presale": "售前：商品功能、规格对比、选购建议、价格优惠、库存咨询等购买前问题",
                    "aftersale": "售后：已购商品的使用故障、质量投诉、维修保养、配件缺失等问题",
                    "logistics": "物流：发货时间、运单进度、配送异常、收货地址修改等运输问题",
                    "returns": "退换货：七天无理由、尺寸不符、错发漏发、退款换货等售后逆向流程",
                    "other": "与购物无关，或无法归入上述四类",
                },
            },
        },
    }

    request = Request(
        JEV_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Jev 请求失败（HTTP {error.code}）：{body}") from error
    except URLError as error:
        raise RuntimeError(f"无法连接 Jev 服务：{error.reason}") from error


def create_specialists(model: ChatOpenAI) -> dict:
    """为四类购物问题分别定义带独立规范和工具的 Agent。"""
    return {
        "presale": create_agent(
            model=model,
            tools=[get_presale_playbook],
            system_prompt=(
                "你是购物平台的售前咨询 Agent。先调用你的售前规范工具，再针对用户的选购问题给出"
                "清晰、实用的建议，并在缺少关键信息时提出一到两个澄清问题。始终用中文回答，"
                "不要声称查过库存、价格或活动，也不要编造商品参数。"
            ),
        ),
        "aftersale": create_agent(
            model=model,
            tools=[get_aftersale_playbook],
            system_prompt=(
                "你是购物平台的售后支持 Agent。先调用售后规范工具，再给出安全、可执行的排查步骤"
                "和需要用户补充的订单信息。不要声称已查询订单、已完成维修或已联系商家。"
            ),
        ),
        "logistics": create_agent(
            model=model,
            tools=[get_logistics_playbook],
            system_prompt=(
                "你是购物平台的物流查询 Agent。先调用物流规范工具，再说明查询所需信息和常见延误原因。"
                "不要编造运单号、包裹位置或送达时间，也不要承诺包裹一定送达。"
            ),
        ),
        "returns": create_agent(
            model=model,
            tools=[get_returns_playbook],
            system_prompt=(
                "你是购物平台的退换货 Agent。先调用退换货规范工具，再说明申请条件、材料和大致流程。"
                "不要声称已提交申请、已退款或已拦截包裹；具体政策以平台公示为准。"
            ),
        ),
    }


def get_agent_text(result: dict) -> str:
    """从 LangChain Agent 结果中取出最后一条 AI 消息。"""
    for message in reversed(result.get("messages", [])):
        if getattr(message, "type", None) == "ai":
            content = message.content
            if isinstance(content, str):
                return content
            return json.dumps(content, ensure_ascii=False)
    raise ValueError("领域 Agent 没有返回回复。")


def chat_once(question: str, api_key: str, specialists: dict | None = None) -> tuple[str, dict]:
    """判断意图并生成回复；返回回复文本和便于展示的判断信息。"""
    question = str(question or "").strip()
    if not question:
        return "不知道", {"reason": "empty_question"}

    classification = classify_question(question, api_key)
    answers = classification["answers"]
    is_shopping = float(answers["is_shopping"]["noul"])
    intent = answers["category"]["choice"]
    meta = {
        "is_shopping_probability": is_shopping,
        "intent": intent,
        "intent_label": CATEGORY_LABELS.get(intent, "其他"),
        "intent_confidence": answers["category"].get("confidence"),
        "request_id": classification.get("request_id"),
    }

    if is_shopping < SHOPPING_THRESHOLD or intent == "other" or intent not in CATEGORY_LABELS:
        return "不知道", meta

    if specialists is None:
        specialists = create_specialists(
            ChatOpenAI(
                model=CHAT_MODEL,
                api_key=os.getenv("OPENAI_API_KEY"),
                base_url=os.getenv("OPENAI_BASE_URL") or None,
                temperature=0.2,
                extra_body={"enable_thinking": False},
            )
        )
    specialist_input = (
        f"用户问题：{question}\n"
        f"Jev 判定的业务类别：{meta['intent_label']}（{intent}）\n"
        f"购物相关性概率：{is_shopping:.3f}\n"
        "请先使用你的规范工具，再给出最终回复。"
    )
    result = specialists[intent].invoke({"messages": [{"role": "user", "content": specialist_input}]})
    return get_agent_text(result), meta


def main() -> None:
    parser = argparse.ArgumentParser(description="基于 Jev 的购物客服机器人")
    parser.add_argument("-q", "--question", help="只回答一个问题后退出")
    parser.add_argument("--demo", action="store_true", help="运行内置演示用例")
    args = parser.parse_args()

    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请先配置 DASHSCOPE_API_KEY（.env 或环境变量）。")
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("请先配置 OPENAI_API_KEY，领域 Agent 需要聊天模型。")

    specialists = create_specialists(
        ChatOpenAI(
            model=CHAT_MODEL,
            api_key=os.getenv("OPENAI_API_KEY"),
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            temperature=0.2,
            extra_body={"enable_thinking": False},
        )
    )

    if args.question:
        questions = [args.question]
    elif args.demo:
        questions = DEMO_QUESTIONS
    else:
        print("购物客服机器人已启动。输入问题回车发送；输入 退出 / quit 结束。")
        questions = None

    if questions is not None:
        for question in questions:
            try:
                answer, meta = chat_once(question, api_key, specialists)
            except Exception as error:  # 单条失败不影响批量演示
                print(f"\n用户：{question}\n错误：{error}")
                continue
            print(f"\n用户：{question}")
            print(f"Jev 判断：购物相关性={meta['is_shopping_probability']:.3f}，"
                  f"类别={meta['intent_label']}，置信度={meta.get('intent_confidence')}")
            print(f"机器人：{answer}")
        return

    while True:
        try:
            question = input("\n用户：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if question.lower() in {"退出", "quit", "exit", "q"}:
            break
        try:
            answer, meta = chat_once(question, api_key, specialists)
        except Exception as error:
            print(f"机器人：抱歉，服务暂时不可用（{error}）")
            continue
        print(f"Jev 判断：购物相关性={meta['is_shopping_probability']:.3f}，类别={meta['intent_label']}")
        print(f"机器人：{answer}", flush=True)


if __name__ == "__main__":
    main()
