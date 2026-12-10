"""把千问的 System One 分类接口适配为 LangChain Runnable。"""

import json

import httpx
from langchain_core.runnables import RunnableLambda


CRITERIA = {
    "非购物": "当前话题与购物无关，例如天气、编程、闲聊。",
    "售前": "购买前咨询规格、选购、价格、库存或商品比较。",
    "售后": "已购商品的使用、故障排查、保修；只说商品有问题也归此类。",
    "物流": "咨询发货、配送、包裹状态；包括换货配送及应要求补充订单号。",
    "退换货": "当前希望咨询或办理退货、退款、换货。",
}


def build_router(config, client: httpx.Client):
    """每轮只发一次 choice 请求，失败交给命令行提示，不自动重试。"""
    endpoint = config["DECISION_API_URL"].rstrip("/")
    if endpoint.endswith("/compatible-mode/v1"):
        endpoint += "/systemone"

    def classify(state):
        payload = {
            "model": config["DECISION_MODEL"],
            "state": json.dumps(state, ensure_ascii=False),
            "questions": {"intent": {
                "type": "choice",
                "instructions": "按当前问题的首要诉求选一类。历史仅用于理解指代和追问；用户换话题时以新话题为准。",
                "criteria": CRITERIA,
            }},
        }
        try:
            response = client.post(
                endpoint, json=payload,
                headers={"Authorization": "Bearer " + config["DASHSCOPE_API_KEY"]},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(f"千问意图识别失败（HTTP {exc.response.status_code}）") from exc
        except httpx.RequestError as exc:
            raise RuntimeError("无法连接千问决策接口，请检查地址与网络") from exc
        try:
            answer = response.json()["answers"]["intent"]
            label = answer["choice"]
            probability = answer["probabilities"][label]
            if label not in CRITERIA or type(probability) not in (int, float) or not 0 <= probability <= 1:
                raise ValueError("类别或概率无效")
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("千问返回的意图或概率无效") from exc
        return label, probability

    return RunnableLambda(classify)
