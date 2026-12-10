"""离线测试用的假客户端与假归档；不发起任何网络请求。"""
import json
from pathlib import Path

from agent.post_interview_scoring import DIMENSIONS
from models import JEVResponse


class FakeJEVClient:
    """按问题 key 返回预设分数；记录每次请求的 state 与 questions。"""

    instances = []

    def __init__(self, *, score_by_key=None, choice_by_key=None, missing_keys=(), error="", url="https://jev.test/v1/systemone", model="decision-model-test"):
        self.score_by_key = score_by_key or {}
        self.choice_by_key = choice_by_key or {}
        self.missing_keys = set(missing_keys)
        self.error = error
        self.requests = []
        self.url = url
        self.model = model
        FakeJEVClient.instances.append(self)

    def request(self, *, state, questions, api_key):
        self.requests.append({"state": state, "questions": questions, "api_key": api_key})
        if self.error:
            return None, self.error
        answers = {}
        for key, item in questions.items():
            if key in self.missing_keys:
                continue
            if getattr(item, "type", "") == "choice":
                answers[key] = {"type": "choice", "choice": self.choice_by_key.get(key, "answered"), "confidence": 0.9}
            else:
                # 未指定时给中间档 2（归一化 50 分），让每个 score 题都有答案。
                answers[key] = {"type": "score", "score": self.score_by_key.get(key, 2), "confidence": 0.8}
        return JEVResponse(answers=answers, model=self.model, request_id=f"req-{len(self.requests)}", latency_ms=12), ""


class FakeLLMClient:
    """替代 Agents SDK 结构化输出客户端；记录任务参数并返回预设结果。"""

    instances = []

    def __init__(self, *, model="", api_key="", base_url="", output=None, error=None):
        self.model = model
        self.api_key = api_key
        self.base_url = base_url
        self.output = output
        self.error = error
        self.calls = []
        FakeLLMClient.instances.append(self)

    def run_structured(self, *, name, instructions, output_type, prompt="", input_content=None):
        self.calls.append({"name": name, "instructions": instructions, "output_type": output_type, "prompt": prompt})
        if self.error:
            raise self.error
        return self.output


def default_score_by_key():
    """overall + 五维 + 前两题的 0-4 档期望分。"""
    keys = ["overall", *DIMENSIONS.keys(), "q1", "q2"]
    return {key: index % 5 for index, key in enumerate(keys)}


class FakeArchive:
    """实现 TranscriptArchive 协议并记录所有写入，供会话线程单元测试使用。"""

    def __init__(self, archive_id="f" * 32):
        self.id = archive_id
        self.metadata = {}
        self.transcripts = []
        self.jsonl = {}
        self.path = Path("/nonexistent") / archive_id

    def update_metadata(self, **updates):
        self.metadata.update(updates)

    def write_transcript(self, transcript):
        self.transcripts.append(list(transcript))

    def append_jsonl(self, name, value, model_type=None):
        self.jsonl.setdefault(name, []).append(value)

    def read_jsonl(self, name, model_type=None):
        return list(self.jsonl.get(name, []))


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
