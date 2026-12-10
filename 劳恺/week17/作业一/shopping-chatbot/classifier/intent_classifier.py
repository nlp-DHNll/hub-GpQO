import os
import httpx
from dataclasses import dataclass

DECISION_API_URL = os.getenv(
    "DECISION_API_URL",
    "https://maas.qianwenaiapi.com/compatible-mode/v1/systemone"
)

@dataclass
class IntentResult:
    is_shopping: bool
    category: str
    shopping_probability: float
    category_confidence: float
    raw: dict

class IntentClassifier:
    """使用千问 AI 平台 Decision Model API 做一次多任务意图判断。"""

    async def classify(self, user_message: str) -> IntentResult:
        api_key = os.getenv("QWEN_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError("未配置 QWEN_API_KEY 或 DASHSCOPE_API_KEY，请在 .env 中设置。")

        payload = {
            "model": os.getenv("DECISION_MODEL", "decision-model"),
            "state": user_message,
            "questions": {
                "is_shopping": {
                    "type": "noul",
                    "instructions": (
                        "判断用户当前这条消息是否与购物、电商商品购买、"
                        "商品咨询、订单、售后、物流、退货、换货或退款有关。"
                    ),
                    "criteria": {
                        "true": "与购物或电商交易服务有关",
                        "false": "与购物或电商交易服务无关"
                    }
                },
                "category": {
                    "type": "choice",
                    "instructions": "判断购物问题所属业务类型。必须选择最匹配的一项；无法判断时选择 other。",
                    "criteria": {
                        "presale": "购买前咨询商品信息、价格、规格、颜色、库存或选购建议",
                        "aftersales": "购买后咨询商品质量、使用、故障、维修或服务投诉，不含物流及退换退款",
                        "logistics": "发货、配送、快递、物流轨迹、签收",
                        "return_refund": "退货、换货、退款、取消订单及相关申请",
                        "other": "购物相关，但不属于以上类型或信息不足以判断"
                    }
                }
            }
        }

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        timeout = float(os.getenv("API_TIMEOUT_SECONDS", "30"))
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(DECISION_API_URL, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        answers = data.get("answers", {})
        shopping_answer = answers.get("is_shopping", {})
        category_answer = answers.get("category", {})

        # 官方响应中 noul 是“是”的概率，choice 是被选中的类别。
        shopping_probability = float(shopping_answer.get("noul", 0.0))
        is_shopping = shopping_probability >= float(
            os.getenv("SHOPPING_THRESHOLD", "0.5")
        )
        category = self._normalize_category(category_answer.get("choice"))
        category_confidence = float(category_answer.get("confidence", 0.0))

        # 非购物问题不允许进入任何业务 Agent。
        if not is_shopping:
            category = "other"
        # 低置信度或兜底分类时，交由入口提示用户补充信息。
        elif category_confidence < float(os.getenv("CATEGORY_CONFIDENCE_THRESHOLD", "0.45")):
            category = "other"

        return IntentResult(
            is_shopping=is_shopping,
            category=category,
            shopping_probability=shopping_probability,
            category_confidence=category_confidence,
            raw=data
        )

    @staticmethod
    def _normalize_category(value):
        value = str(value or "other").strip().lower()
        aliases = {
            "售前": "presale", "售后": "aftersales",
            "物流": "logistics", "退换货": "return_refund",
            "退款": "return_refund", "退货": "return_refund",
            "换货": "return_refund"
        }
        value = aliases.get(value, value)
        allowed = {"presale", "aftersales", "logistics", "return_refund", "other"}
        return value if value in allowed else "other"
