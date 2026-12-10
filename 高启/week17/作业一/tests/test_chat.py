"""仅替换 HTTP 响应，实际运行路由、四个 LangChain Agent 和 DeepSeek 客户端。"""

import json
import unittest
from collections import deque
from unittest.mock import patch

import httpx

from deepseek_client import ROOT, build_model
from main import answer_turn, build_agents
from router import build_router


class ShoppingDemoTest(unittest.TestCase):
    def setUp(self):
        config = {
            "DASHSCOPE_API_KEY": "offline-qwen", "DECISION_MODEL": "decision-model",
            "DECISION_API_URL": "https://qwen.test/compatible-mode/v1/systemone",
            "DEEPSEEK_API_KEY": "offline-deepseek", "DEEPSEEK_MODEL": "test-model",
            "DEEPSEEK_BASE_URL": "https://deepseek.test",
        }
        data = json.loads((ROOT / "demo_data.json").read_text(encoding="utf-8"))
        self.orders = data["orders"]
        self.history = deque(maxlen=3)
        self.states = []
        self.chats = []
        self.qwen_status = self.deepseek_status = 200
        self.client = self.enterContext(httpx.Client())
        self.router = build_router(config, self.client)
        model = build_model(config)
        self.addCleanup(model.root_client.close)
        self.agents = build_agents(model, data)
        self.enterContext(patch.object(httpx.Client, "send", autospec=True, side_effect=self.respond))

    def respond(self, client, request, **kwargs):
        body = json.loads(request.content)
        if request.url.host == "qwen.test":
            self.assertEqual(request.url.path, "/compatible-mode/v1/systemone")
            self.assertEqual(request.headers["Authorization"], "Bearer offline-qwen")
            self.assertEqual(set(body["questions"]["intent"]["criteria"]), {"非购物","售前","售后","物流","退换货"})
            self.states.append(json.loads(body["state"]))
            payload = {"answers": {"intent": {"choice": self.label, "probabilities": {self.label: 0.94}}}}
            return httpx.Response(self.qwen_status, json=payload, request=request)
        self.assertEqual(request.url.host, "deepseek.test")
        self.assertEqual(request.url.path, "/chat/completions")
        self.assertEqual(request.headers["Authorization"], "Bearer offline-deepseek")
        self.chats.append(body["messages"])
        payload = {"id": "offline", "created": 0, "object": "chat.completion", "model": "test-model",
                   "choices": [{"index": 0, "finish_reason": "stop",
                                "message": {"role": "assistant", "content": "演示回复"}}]}
        return httpx.Response(self.deepseek_status, json=payload, request=request)

    def turn(self, question, label):
        self.label = label
        return answer_turn(question, self.history, self.router, self.agents, self.orders)

    def test_roles_and_topic_change(self):
        for label, question, keyword in [
            ("售前", "耳机支持蓝牙吗？", "蓝牙 5.3"), ("售后", "左耳没声音", "重新配对"),
            ("退换货", "那能换一副吗？", "15 天"),
        ]:
            self.assertIn(f"[{label} Agent", self.turn(question, label))
            self.assertIn(keyword, self.chats[-1][0]["content"])
        self.assertEqual(self.states[-1]["近期问答"][-1]["问题"], "左耳没声音")
        self.assertEqual(self.turn("明天下雨吗？", "非购物"), "不知道")
        self.assertEqual(len(self.chats), 3)
        self.assertNotIn("售前", [t["意图"] for t in self.history])

    def test_order_followup_and_unknown(self):
        self.assertIn("请提供", self.turn("我的包裹到哪了？", "物流"))
        self.assertIn("物流 Agent", self.turn("DEMO001", "物流"))
        self.assertIn("杭州转运中心", self.chats[-1][-1]["content"])
        self.assertIn("请提供", self.states[-1]["近期问答"][-1]["回复"])
        self.assertIn("查不到订单 DEMO0019", self.turn("查这单 DEMO0019", "物流"))
        self.assertEqual(len(self.chats), 1)

    def test_errors_do_not_change_history(self):
        self.qwen_status = 401
        with self.assertRaisesRegex(RuntimeError, "千问.*401"):
            self.turn("查物流", "物流")
        self.qwen_status = 200
        with self.assertRaisesRegex(RuntimeError, "意图或概率无效"):
            self.turn("查物流", "未知类别")
        self.deepseek_status = 429
        with self.assertRaisesRegex(RuntimeError, "DeepSeek.*429"):
            self.turn("耳机多少钱？", "售前")
        self.assertFalse(self.history)
