# week17 作业一 · 购物客服对话机器人 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现一个购物客服对话机器人：JEV 决策模型判断问题是否购物相关并分为售前 / 售后 / 物流 / 退换货，LangGraph 把问题路由到四个单独定义的 Agent 之一回复，非购物问题回答"不知道"；FastAPI 以 SSE 输出，Vue3 聊天页展示命中的 Agent 与路由结果。

**Architecture:** `backend/graph.py` 是一张 LangGraph 图：`router` 节点调 JEV（`noul` + `choice` 一次前向），条件边指向四个 Agent 节点或 `clarify` / `unknown` 固定话术节点；节点通过 stream writer 推 custom 事件，`backend/main.py` 把事件翻成 SSE；`frontend/` 用 Vue3 + element-plus 渲染，气泡标题是命中的 Agent，脚注是路由结果。图只接收注入的客户端，`MOCK_MODE=1` 与测试用假客户端，开发全程不触网。

**Tech Stack:** Python 3.12（conda 环境 py312）、langgraph 1.2、FastAPI 0.140、sse-starlette 3.4、openai 2.50、python-dotenv、pydantic、pytest、ruff；Vue 3.5、element-plus、Vite 6、pnpm。

**Spec:** `邓帅/week17/作业一/design.md`（与本计划同目录）

## Global Constraints

- **零真实请求**：开发与测试全程不调用 JEV / LLM 的真实接口（按量计费）。测试一律注入假客户端；本地起服务必须带 `MOCK_MODE=1`。真实验收由用户执行。
- **工作目录**：`邓帅/week17/作业一/`。下文相对路径都相对于它，所有命令都在这个目录下执行。
- **Python 解释器**：一律用 `/opt/miniconda3/envs/py312/bin/python`。下文每段命令第一行 `PY=/opt/miniconda3/envs/py312/bin/python` 就是在定义它。
- **Node / pnpm**：默认 node 是 v16，跑不了 pnpm。前端命令一律写成 `PATH=~/.nvs/default/bin:$PATH pnpm …`（node 20.12、pnpm 10.26）。
- **零新依赖**：后端不新增 Python 包；前端只用 vue / element-plus / vite / @vitejs/plugin-vue，不引入 marked。
- **密钥**：只在 `backend/config.py` 读 `.env`；不把密钥写进代码、日志、测试、提交；代码里不写模型名。
- **单轮**：每条消息独立路由与回复，不带对话历史，不用 checkpointer。
- **代码风格**：注释与界面文案用中文；ruff `line-length = 100`、`target-version = "py312"`；每个任务收尾时 `pytest` 与 `ruff check backend` 全绿。
- **不入库**：`node_modules/`、`dist/`、`.ruff_cache/` 由 `作业一/.gitignore` 忽略；`frontend/pnpm-lock.yaml` 要入库。
- **提交**：每个任务最后做一次工作提交——只 `git add` 该任务列出的文件；信息格式 `feat:week17 作业一 (k/7) 标题`，并用第二个 `-m` 带上 `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`。不要 push，不要 `git add` 作业目录之外的内容，不要压缩、改写或删除已有提交。

---

### Task 1: 工程骨架、配置与数据结构

**Files:**
- Create: `.gitignore`
- Create: `requirements.txt`
- Create: `backend/pyproject.toml`
- Create: `backend/config.py`
- Create: `backend/schemas.py`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Consumes: 无（第一个任务）
- Produces:
  - `config.BACKEND_DIR: Path`、`config.QUESTION_MAX_LENGTH = 500`、`config.JEV_URL: str`、`config.JEV_MODEL: str`、`config.MOCK_MODE: bool`
  - `config.jev_api_key() -> str`（取 `DASHSCOPE_API_KEY`，回退 `API_KEY`）
  - `config.llm_settings() -> tuple[str, str, str]`（`API_KEY`、`BASE_URL`、`BASE_MODEL`）
  - `config.merge_env_files(start_dir: Path) -> dict[str, str]`
  - `schemas.JEVError(RuntimeError)`；`schemas.RoutingDecision(is_shopping, category, confidence, probabilities, latency_ms, input_tokens)`；`schemas.AgentSpec(key, name, instructions)`；`schemas.RouteEvent`、`schemas.AgentEvent`、`schemas.ErrorEvent`；`schemas.JEVLike`、`schemas.LLMLike`（Protocol）；`schemas.CATEGORY_OPTIONS`

- [ ] **Step 1: 创建 pytest 与 ruff 配置 `backend/pyproject.toml`**

`pythonpath = ["."]` 让 `backend/tests/` 里的测试能把 `backend/` 下的模块当顶层模块导入（`from config import …`）。

```toml
[tool.ruff]
line-length = 100
target-version = "py312"

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
```

- [ ] **Step 2: 写失败的测试 `backend/tests/test_config.py`**

```python
"""配置：.env 逐级合并（近的覆盖远的、空值不遮蔽）与取值优先级。"""

from pathlib import Path

import config


def _write_env(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_merge_prefers_nearer_file_and_skips_empty_values(tmp_path: Path) -> None:
    _write_env(tmp_path / ".env", 'API_KEY="outer-key"\nBASE_MODEL=qwen-max\n')
    _write_env(tmp_path / "a" / ".env", "API_KEY=\nBASE_MODEL=qwen-flash\n")

    merged = config.merge_env_files(tmp_path / "a" / "b")

    assert merged == {"API_KEY": "outer-key", "BASE_MODEL": "qwen-flash"}


def test_setting_prefers_process_env_over_env_file(monkeypatch) -> None:
    monkeypatch.setattr(config, "_ENV", {"BASE_MODEL": "from-env-file"})
    monkeypatch.delenv("BASE_MODEL", raising=False)
    assert config.setting("BASE_MODEL") == "from-env-file"

    monkeypatch.setenv("BASE_MODEL", "from-process")
    assert config.setting("BASE_MODEL") == "from-process"


def test_jev_key_falls_back_to_api_key_then_empty(monkeypatch) -> None:
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)

    monkeypatch.setattr(config, "_ENV", {"API_KEY": "shared-key"})
    assert config.jev_api_key() == "shared-key"

    monkeypatch.setattr(config, "_ENV", {})
    assert config.jev_api_key() == ""


def test_is_mock_mode() -> None:
    assert config.is_mock_mode("1")
    assert config.is_mock_mode(" TRUE ")
    assert config.is_mock_mode("yes")
    assert not config.is_mock_mode("0")
    assert not config.is_mock_mode("")
```

- [ ] **Step 3: 运行测试，确认它失败**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
```

Expected: 收集阶段报错，`ModuleNotFoundError: No module named 'config'`。

- [ ] **Step 4: 实现 `backend/config.py`**

```python
"""运行配置：从 backend/ 逐级向上合并 .env（近的覆盖远的），进程环境变量优先。

不用裸 load_dotenv()：它只认向上找到的第一个 .env，在 作业一/.env 里写一行覆盖
会把上级 邓帅/.env 的 API_KEY 挡掉。
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values

BACKEND_DIR = Path(__file__).resolve().parent

DEFAULT_JEV_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1/systemone"
DEFAULT_JEV_MODEL = "decision-model"
QUESTION_MAX_LENGTH = 500
MOCK_MODE_VALUES = {"1", "true", "yes", "on"}


def merge_env_files(start_dir: Path) -> dict[str, str]:
    """收集 start_dir 及其每一级上级目录的 .env；越近的目录优先级越高。

    空值（如只占位的 `API_KEY=`）不写入，避免遮蔽上级已有的值。
    """
    merged: dict[str, str] = {}
    for directory in reversed([start_dir, *start_dir.parents]):
        env_path = directory / ".env"
        if not env_path.is_file():
            continue
        for key, value in dotenv_values(env_path).items():
            if value:
                merged[key] = value
    return merged


_ENV = merge_env_files(BACKEND_DIR)


def setting(name: str, default: str = "", *fallbacks: str) -> str:
    """按“进程环境变量 → .env → 备用名 → 默认值”的顺序取第一个非空值。"""
    for candidate in (name, *fallbacks):
        value = os.getenv(candidate) or _ENV.get(candidate, "")
        if value:
            return value
    return default


def jev_api_key() -> str:
    """JEV 用的 DashScope 密钥；未单独配置时回退 Agent 回复用的 API_KEY。"""
    return setting("DASHSCOPE_API_KEY", "", "API_KEY")


def llm_settings() -> tuple[str, str, str]:
    """Agent 回复用的 (api_key, base_url, model)。"""
    return setting("API_KEY"), setting("BASE_URL"), setting("BASE_MODEL")


JEV_URL = setting("JEV_URL", DEFAULT_JEV_URL)
JEV_MODEL = setting("JEV_MODEL", DEFAULT_JEV_MODEL)


def is_mock_mode(value: str) -> bool:
    """MOCK_MODE 的真值判定：1 / true / yes / on（不分大小写）。"""
    return value.strip().lower() in MOCK_MODE_VALUES


MOCK_MODE = is_mock_mode(setting("MOCK_MODE", "0"))
```

- [ ] **Step 5: 实现 `backend/schemas.py`**

后面所有任务共用的数据结构在这里一次写齐；本任务没有直接测它的用例，它由后续任务的测试覆盖。

```python
"""路由判定、Agent 定义、SSE 事件与客户端接口的数据结构。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from pydantic import BaseModel, Field

CATEGORIES = ("presale", "aftersale", "logistics", "return_exchange")
CATEGORY_OPTIONS = (*CATEGORIES, "other")


class JEVError(RuntimeError):
    """JEV 请求在重试后仍失败，或返回了不合约定的响应。"""


class RoutingDecision(BaseModel):
    """一次 JEV 判定：是否购物相关 + 四分类及其置信度、概率分布。"""

    is_shopping: float = Field(ge=0.0, le=1.0)
    category: str
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(default_factory=dict)
    latency_ms: float = 0.0
    input_tokens: int = 0


class AgentSpec(BaseModel):
    """一个类型 Agent 的单独定义：类别键、显示名、system prompt 全文。"""

    key: str
    name: str
    instructions: str

    model_config = {"frozen": True}


class RouteEvent(BaseModel):
    is_shopping: float
    category: str
    confidence: float
    probabilities: dict[str, float]
    latency_ms: float
    input_tokens: int
    target: str


class AgentEvent(BaseModel):
    node: str
    name: str
    category: str


class ErrorEvent(BaseModel):
    message: str


class JEVLike(Protocol):
    """路由图依赖的 JEV 客户端接口（真实与假客户端一致）。"""

    def decide(self, question: str) -> RoutingDecision: ...


class LLMLike(Protocol):
    """路由图依赖的回复客户端接口（真实与假客户端一致）。"""

    def stream_reply(self, spec: AgentSpec, question: str) -> AsyncIterator[str]: ...
```

- [ ] **Step 6: 运行测试，确认通过**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
```

Expected: `4 passed`。

- [ ] **Step 7: 运行 ruff**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m ruff check backend
```

Expected: `All checks passed!`。

- [ ] **Step 8: 创建 `requirements.txt` 与 `.gitignore`**

`requirements.txt`：

```text
# 后端运行依赖（py312 环境均已安装；这里记录直接依赖与版本下限）
fastapi>=0.115
uvicorn>=0.30
sse-starlette>=2.0
langgraph>=1.0
openai>=1.50
python-dotenv>=1.0
pydantic>=2.0
# 开发
pytest>=8.0
ruff>=0.6
```

`.gitignore`（仓库根没有忽略 `dist/` 和 `.ruff_cache/`，靠这个文件）：

```text
node_modules/
dist/
.ruff_cache/
*.local
.DS_Store
```

- [ ] **Step 9: 提交**

```bash
git add .gitignore requirements.txt backend/pyproject.toml backend/config.py backend/schemas.py backend/tests/test_config.py
git commit -m "feat:week17 作业一 (1/7) 工程骨架、配置与数据结构" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: JEV 客户端

**Files:**
- Create: `backend/jev_client.py`
- Test: `backend/tests/test_jev_client.py`

**Interfaces:**
- Consumes: `schemas.JEVError`、`schemas.RoutingDecision`、`schemas.CATEGORY_OPTIONS`（Task 1）
- Produces:
  - `jev_client.JEVClient(*, api_key: str, url: str, model: str, timeout: float = 10.0, retries: int = 1)`，方法 `decide(question: str) -> RoutingDecision`；失败抛 `JEVError`
  - `jev_client.parse_response(payload: dict) -> RoutingDecision`、`jev_client.build_questions() -> dict[str, dict]`
  - `jev_client.CATEGORY_CRITERIA`（五个选项的说明文案）

- [ ] **Step 1: 写失败的测试 `backend/tests/test_jev_client.py`**

`urlopen` 全部用 monkeypatch 替换，不会发出任何网络请求。

```python
"""JEVClient：请求体、响应解析与错误分支；urlopen 全部 mock，不触网。"""

import io
import json
import urllib.error

import pytest

import jev_client
from jev_client import JEVClient, JEVError, parse_response
from schemas import RoutingDecision

# 结构取自官方文档的响应样例，内容换成购物路由的两个问题
SAMPLE_RESPONSE = {
    "model": "decision-model",
    "request_id": "7b986c65-b223-9341-b5f0-b988e27ecaac",
    "answers": {
        "is_shopping": {"type": "noul", "noul": 1.0},
        "category": {
            "type": "choice",
            "choice": "logistics",
            "confidence": 0.88,
            "probabilities": {
                "presale": 0.06,
                "aftersale": 0.0,
                "logistics": 0.94,
                "return_exchange": 0.0,
                "other": 0.0,
            },
        },
    },
    "usage": {"input_tokens": 270},
    "latency_ms": 90.8,
}


def make_client(**overrides) -> JEVClient:
    params = {
        "api_key": "test-key",
        "url": "https://jev.example/systemone",
        "model": "decision-model",
    }
    params.update(overrides)
    return JEVClient(**params)


def respond_with(payload: dict) -> io.BytesIO:
    return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def test_parse_response_reads_both_answers() -> None:
    decision = parse_response(SAMPLE_RESPONSE)

    assert decision == RoutingDecision(
        is_shopping=1.0,
        category="logistics",
        confidence=0.88,
        probabilities={
            "presale": 0.06,
            "aftersale": 0.0,
            "logistics": 0.94,
            "return_exchange": 0.0,
            "other": 0.0,
        },
        latency_ms=90.8,
        input_tokens=270,
    )


def test_parse_response_rejects_unknown_category() -> None:
    payload = json.loads(json.dumps(SAMPLE_RESPONSE))
    payload["answers"]["category"]["choice"] = "weather"

    with pytest.raises(JEVError, match="未知类别"):
        parse_response(payload)


def test_parse_response_rejects_missing_answer() -> None:
    with pytest.raises(JEVError, match="不合约定的格式"):
        parse_response({"answers": {"is_shopping": {"noul": 1.0}}})


def test_decide_sends_state_and_two_questions(monkeypatch) -> None:
    seen = {}

    def fake_urlopen(request, timeout):
        seen["body"] = json.loads(request.data.decode("utf-8"))
        seen["auth"] = request.get_header("Authorization")
        seen["timeout"] = timeout
        return respond_with(SAMPLE_RESPONSE)

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    decision = make_client().decide("我上周买的耳机什么时候能到？")

    assert decision.category == "logistics"
    assert seen["auth"] == "Bearer test-key"
    assert seen["timeout"] == 10.0
    body = seen["body"]
    assert body["model"] == "decision-model"
    assert body["state"] == {"user_question": "我上周买的耳机什么时候能到？"}
    assert body["questions"]["is_shopping"]["type"] == "noul"
    assert body["questions"]["category"]["type"] == "choice"
    assert set(body["questions"]["category"]["criteria"]) == {
        "presale",
        "aftersale",
        "logistics",
        "return_exchange",
        "other",
    }


def test_decide_retries_once_on_5xx_then_succeeds(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                request.full_url, 503, "Service Unavailable", {}, io.BytesIO(b"busy")
            )
        return respond_with(SAMPLE_RESPONSE)

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    decision = make_client().decide("今天天气怎么样？")

    assert decision.category == "logistics"
    assert len(calls) == 2


def test_decide_does_not_retry_on_4xx(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(
            request.full_url, 401, "Unauthorized", {}, io.BytesIO(b"bad key")
        )

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(JEVError, match="401"):
        make_client().decide("今天天气怎么样？")
    assert len(calls) == 1


def test_decide_gives_up_after_one_retry(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(JEVError, match="已重试 1 次"):
        make_client().decide("今天天气怎么样？")
    assert len(calls) == 2


def test_decide_without_api_key_fails_fast() -> None:
    with pytest.raises(JEVError, match="密钥"):
        make_client(api_key="").decide("今天天气怎么样？")
```

- [ ] **Step 2: 运行测试，确认它失败**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend/tests/test_jev_client.py -q
```

Expected: `ModuleNotFoundError: No module named 'jev_client'`。

- [ ] **Step 3: 实现 `backend/jev_client.py`**

```python
"""JEV（千问AI平台决策模型）客户端：一次前向回答“是否购物相关 + 四分类”。"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from pydantic import ValidationError

from schemas import CATEGORY_OPTIONS, JEVError, RoutingDecision

IS_SHOPPING_QUESTION = (
    "用户的问题是否与购物相关？购物相关指：购买前的商品咨询、下单后的售后支持、"
    "物流配送、退换货。闲聊、写作、编程、天气、新闻等与购物无关的问题算不相关。"
)
CATEGORY_QUESTION = "若与购物相关，用户的问题属于哪一类？按问题的主要意图判断。"
CATEGORY_CRITERIA = {
    "presale": "售前：商品推荐、参数对比、价格优惠、下单前的咨询",
    "aftersale": "售后：商品质量问题、使用故障、维修、投诉",
    "logistics": "物流：发货进度、快递到哪了、配送时间、收货",
    "return_exchange": "退换货：退货、换货、退款进度与政策",
    "other": "其他或无法判断",
}


class _RetryableError(RuntimeError):
    """网络错误、超时或 5xx：值得重试一次。"""


def build_questions() -> dict[str, dict]:
    """一次 JEV 请求携带的两个 typed 问题。"""
    return {
        "is_shopping": {"type": "noul", "instructions": IS_SHOPPING_QUESTION},
        "category": {
            "type": "choice",
            "instructions": CATEGORY_QUESTION,
            "criteria": CATEGORY_CRITERIA,
        },
    }


def parse_response(payload: dict) -> RoutingDecision:
    """把 /systemone 的响应解析成 RoutingDecision；不合约定的响应抛 JEVError。"""
    try:
        answers = payload["answers"]
        decision = RoutingDecision(
            is_shopping=float(answers["is_shopping"]["noul"]),
            category=str(answers["category"]["choice"]),
            confidence=float(answers["category"]["confidence"]),
            probabilities={
                key: float(value) for key, value in answers["category"]["probabilities"].items()
            },
            latency_ms=float(payload.get("latency_ms", 0.0)),
            input_tokens=int(payload.get("usage", {}).get("input_tokens", 0)),
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise JEVError(f"JEV 响应不合约定的格式：{payload!r}") from exc
    if decision.category not in CATEGORY_OPTIONS:
        raise JEVError(f"JEV 返回了未知类别：{decision.category!r}")
    return decision


class JEVClient:
    """同步 urllib 客户端；网络错误 / 超时 / 5xx 重试一次，4xx 不重试。"""

    def __init__(
        self,
        *,
        api_key: str,
        url: str,
        model: str,
        timeout: float = 10.0,
        retries: int = 1,
    ):
        self.api_key = api_key
        self.url = url
        self.model = model
        self.timeout = timeout
        self.retries = retries

    def decide(self, question: str) -> RoutingDecision:
        if not self.api_key:
            raise JEVError("缺少 JEV 密钥（DASHSCOPE_API_KEY，或回退的 API_KEY）")
        body = json.dumps(
            {
                "model": self.model,
                "state": {"user_question": question},
                "questions": build_questions(),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        last_error: _RetryableError | None = None
        for _ in range(self.retries + 1):
            try:
                return self._post(body)
            except _RetryableError as exc:
                last_error = exc
        raise JEVError(f"JEV 请求失败（已重试 {self.retries} 次）：{last_error}") from last_error

    def _post(self, body: bytes) -> RoutingDecision:
        request = urllib.request.Request(
            self.url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(500).decode("utf-8", errors="replace")
            if exc.code >= 500:
                raise _RetryableError(f"HTTP {exc.code}：{detail}") from exc
            raise JEVError(f"JEV 请求失败（HTTP {exc.code}）：{detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise _RetryableError(f"网络错误：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise JEVError("JEV 返回的不是 JSON") from exc
        return parse_response(payload)
```

- [ ] **Step 4: 运行测试，确认通过**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
```

Expected: `12 passed`（Task 1 的 4 个 + 本任务 8 个）。

- [ ] **Step 5: 运行 ruff**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m ruff check backend
```

Expected: `All checks passed!`。

- [ ] **Step 6: 提交**

```bash
git add backend/jev_client.py backend/tests/test_jev_client.py
git commit -m "feat:week17 作业一 (2/7) JEV 客户端" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Agent 回复客户端

**Files:**
- Create: `backend/llm_client.py`
- Test: `backend/tests/test_llm_client.py`

**Interfaces:**
- Consumes: `schemas.AgentSpec`（Task 1）
- Produces: `llm_client.LLMClient(*, api_key: str, base_url: str, model: str, client: AsyncOpenAI | None = None)`，方法 `async stream_reply(spec: AgentSpec, question: str) -> AsyncIterator[str]`；常量 `llm_client.TEMPERATURE = 0.3`、`llm_client.MAX_TOKENS = 800`

- [ ] **Step 1: 写失败的测试 `backend/tests/test_llm_client.py`**

OpenAI 客户端用桩对象替换（`client=` 参数），不创建真实的 `AsyncOpenAI`。

```python
"""LLMClient：只取 delta.content，忽略 reasoning_content 与空块；OpenAI 客户端用桩替换。"""

import asyncio
from types import SimpleNamespace

from llm_client import LLMClient
from schemas import AgentSpec

SPEC = AgentSpec(key="logistics", name="物流客服 Agent", instructions="你是物流客服。")


def chunk(content=None, reasoning=None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(delta=SimpleNamespace(content=content, reasoning_content=reasoning))
        ]
    )


class StubCompletions:
    def __init__(self, chunks):
        self._chunks = chunks
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)

        async def gen():
            for item in self._chunks:
                yield item

        return gen()


def make_client(chunks):
    stub = SimpleNamespace(chat=SimpleNamespace(completions=StubCompletions(chunks)))
    client = LLMClient(
        api_key="k", base_url="https://llm.example/v1", model="test-model", client=stub
    )
    return client, stub.chat.completions


def collect(agen):
    async def run():
        return [piece async for piece in agen]

    return asyncio.run(run())


def test_stream_reply_yields_only_content() -> None:
    client, completions = make_client(
        [
            chunk(content=None, reasoning="先想一想"),
            SimpleNamespace(choices=[]),
            chunk(content="您好"),
            chunk(content="！"),
        ]
    )

    pieces = collect(client.stream_reply(SPEC, "在吗"))

    assert pieces == ["您好", "！"]
    (call,) = completions.calls
    assert call["model"] == "test-model"
    assert call["stream"] is True
    assert call["temperature"] == 0.3
    assert call["max_tokens"] == 800
    assert call["messages"] == [
        {"role": "system", "content": "你是物流客服。"},
        {"role": "user", "content": "在吗"},
    ]
```

- [ ] **Step 2: 运行测试，确认它失败**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend/tests/test_llm_client.py -q
```

Expected: `ModuleNotFoundError: No module named 'llm_client'`。

- [ ] **Step 3: 实现 `backend/llm_client.py`**

```python
"""Agent 回复客户端：按 AgentSpec 的 instructions 流式生成纯文本回复。"""

from __future__ import annotations

from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from schemas import AgentSpec

TEMPERATURE = 0.3
MAX_TOKENS = 800


class LLMClient:
    """只取 delta.content； reasoning_content（若有）一律忽略。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        client: AsyncOpenAI | None = None,
    ):
        self._client = client or AsyncOpenAI(api_key=api_key, base_url=base_url)
        self.model = model

    async def stream_reply(self, spec: AgentSpec, question: str) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": spec.instructions},
                {"role": "user", "content": question},
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            stream=True,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            content = chunk.choices[0].delta.content
            if content:
                yield content
```

- [ ] **Step 4: 运行测试，确认通过**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
```

Expected: `13 passed`。

- [ ] **Step 5: 运行 ruff**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m ruff check backend
```

Expected: `All checks passed!`。

- [ ] **Step 6: 提交**

```bash
git add backend/llm_client.py backend/tests/test_llm_client.py
git commit -m "feat:week17 作业一 (3/7) Agent 回复客户端" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: 假客户端与 LangGraph 路由图

**Files:**
- Create: `backend/fakes.py`
- Create: `backend/graph.py`
- Create: `backend/tests/conftest.py`
- Test: `backend/tests/test_graph.py`

**Interfaces:**
- Consumes: `schemas.JEVError`、`schemas.RoutingDecision`、`schemas.AgentSpec`、`schemas.JEVLike`、`schemas.LLMLike`、`schemas.RouteEvent`、`schemas.AgentEvent`、`schemas.ErrorEvent`（Task 1）；`jev_client.JEVError`（Task 2 从 `schemas` 再导出，`fakes.py` 从 `jev_client` 导入它）
- Produces:
  - `fakes.FakeJEVClient(error: str | None = None)`，方法 `decide(question: str) -> RoutingDecision`
  - `fakes.FakeLLMClient()`，属性 `calls: list[str]`，方法 `async stream_reply(spec: AgentSpec, question: str) -> AsyncIterator[str]`
  - `fakes.FAKE_REPLIES: dict[str, str]`、`fakes.CATEGORY_KEYWORDS`
  - `graph.AGENTS: dict[str, AgentSpec]`（键：`presale` / `aftersale` / `logistics` / `return_exchange`）
  - `graph.UNKNOWN_TEXT: str`、`graph.CLARIFY_TEXT: str`、`graph.resolve_target(decision: RoutingDecision) -> str`
  - `graph.build_graph(jev: JEVLike, llm: LLMLike)`，返回已编译的图；`graph.astream(state, stream_mode="custom")` 产出事件字典 `{"type": "route" | "agent" | "token" | "error", …}`
  - pytest fixtures：`fake_llm`、`graph`（`backend/tests/conftest.py`）

- [ ] **Step 1: 写测试装配 `backend/tests/conftest.py`**

```python
"""测试装配：固定注入假客户端，任何测试都不触网。"""

import pytest

from fakes import FakeJEVClient, FakeLLMClient
from graph import build_graph


@pytest.fixture
def fake_llm() -> FakeLLMClient:
    return FakeLLMClient()


@pytest.fixture
def graph(fake_llm):
    """假 JEV + 假 LLM 编译出的路由图。"""
    return build_graph(FakeJEVClient(), fake_llm)
```

- [ ] **Step 2: 写失败的测试 `backend/tests/test_graph.py`**

```python
"""路由图：六个去向 + JEV 失败 + LLM 失败；全部使用假客户端，不触网。"""

import asyncio

import pytest

from fakes import FAKE_REPLIES, FakeJEVClient
from graph import AGENTS, CLARIFY_TEXT, UNKNOWN_TEXT, build_graph
from schemas import AgentSpec, JEVError


def collect(graph, question: str) -> list[dict]:
    """跑一遍图，收集全部 custom 事件。"""

    async def run() -> list[dict]:
        events = []
        async for event in graph.astream(
            {"question": question, "decision": None, "node": "", "reply": ""}, stream_mode="custom"
        ):
            events.append(event)
        return events

    return asyncio.run(run())


def types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


def reply(events: list[dict]) -> str:
    return "".join(event["text"] for event in events if event["type"] == "token")


@pytest.mark.parametrize(
    ("question", "agent_key"),
    [
        ("想买一款 500 元以内的蓝牙耳机，有什么推荐？", "presale"),
        ("刚买的电饭煲按键失灵了，怎么办？", "aftersale"),
        ("我昨天下单的鞋子什么时候能发货？", "logistics"),
        ("买了七天的外套想退货，怎么申请？", "return_exchange"),
    ],
)
def test_shopping_question_reaches_matching_agent(graph, fake_llm, question, agent_key) -> None:
    events = collect(graph, question)

    assert types(events)[:2] == ["route", "agent"]
    assert types(events)[2:] == ["token"] * (len(events) - 2)
    route, agent = events[0], events[1]
    assert route["target"] == f"{agent_key}_agent"
    assert route["is_shopping"] >= 0.5
    assert route["category"] == agent_key
    assert agent == {
        "type": "agent",
        "node": f"{agent_key}_agent",
        "name": AGENTS[agent_key].name,
        "category": agent_key,
    }
    assert reply(events) == FAKE_REPLIES[agent_key]
    assert fake_llm.calls == [agent_key]


def test_non_shopping_question_gets_unknown_without_llm(graph, fake_llm) -> None:
    events = collect(graph, "今天天气怎么样？")

    assert types(events) == ["route", "agent", "token"]
    assert events[0]["is_shopping"] < 0.5
    assert events[0]["target"] == "unknown"
    assert events[1]["category"] == "none"
    assert reply(events) == UNKNOWN_TEXT
    assert "不知道" in UNKNOWN_TEXT
    assert fake_llm.calls == []


def test_unclear_category_gets_clarify_without_llm(graph, fake_llm) -> None:
    events = collect(graph, "我的订单有问题")

    assert types(events) == ["route", "agent", "token"]
    assert events[0]["is_shopping"] >= 0.5
    assert events[0]["category"] == "other"
    assert events[0]["target"] == "clarify"
    assert events[1]["category"] == "other"
    assert reply(events) == CLARIFY_TEXT
    assert fake_llm.calls == []


def test_route_event_carries_probabilities_and_latency(graph) -> None:
    events = collect(graph, "我昨天下单的鞋子什么时候能发货？")

    route = events[0]
    expected_keys = {"presale", "aftersale", "logistics", "return_exchange", "other"}
    assert set(route["probabilities"]) == expected_keys
    assert route["confidence"] == 0.95
    assert route["latency_ms"] == 88.0
    assert route["input_tokens"] == 260


def test_jev_failure_emits_only_error(fake_llm) -> None:
    graph = build_graph(FakeJEVClient(error="JEV 请求失败（HTTP 503）"), fake_llm)

    events = collect(graph, "我昨天下单的鞋子什么时候能发货？")

    assert types(events) == ["error"]
    assert "503" in events[0]["message"]
    assert fake_llm.calls == []


def test_llm_failure_emits_agent_then_error(fake_llm) -> None:
    class BrokenLLM:
        async def stream_reply(self, spec: AgentSpec, question: str):
            raise RuntimeError("上游模型超时")
            yield ""  # pragma: no cover — 让本函数成为异步生成器

    graph = build_graph(FakeJEVClient(), BrokenLLM())

    events = collect(graph, "我昨天下单的鞋子什么时候能发货？")

    assert types(events) == ["route", "agent", "error"]
    assert "上游模型超时" in events[2]["message"]


def test_four_agents_are_defined_separately() -> None:
    assert list(AGENTS) == ["presale", "aftersale", "logistics", "return_exchange"]
    assert len({spec.instructions for spec in AGENTS.values()}) == 4
    assert len({spec.name for spec in AGENTS.values()}) == 4


def test_jev_error_is_not_swallowed_as_decision() -> None:
    with pytest.raises(JEVError):
        FakeJEVClient(error="boom").decide("随便问问")
```

- [ ] **Step 3: 运行测试，确认它失败**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend/tests/test_graph.py -q
```

Expected: `ModuleNotFoundError: No module named 'fakes'`。

- [ ] **Step 4: 实现假客户端 `backend/fakes.py`**

演示模式（`MOCK_MODE=1`）和测试共用；方法签名与真实客户端一致。

```python
"""离线假客户端：MOCK_MODE 与测试共用，方法签名与真实客户端一致，任何情况都不触网。"""

from __future__ import annotations

from collections.abc import AsyncIterator

from jev_client import JEVError
from schemas import AgentSpec, RoutingDecision

# 字典顺序即优先级：退换货 > 售后 > 物流 > 售前（买 / 价格 这类售前词最泛，常与其他类别共现）
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "return_exchange": ("退货", "换货", "退款"),
    "aftersale": ("坏", "故障", "维修", "保修", "失灵"),
    "logistics": ("发货", "快递", "物流", "配送", "到货", "什么时候到"),
    "presale": ("推荐", "买", "价格", "优惠", "参数"),
}
SHOPPING_INTENT_KEYWORDS = ("订单", "下单", "商品", "店铺")

FAKE_REPLIES = {
    "presale": "【演示】我是售前客服 Agent。500 元以内可以看 A、B 两款耳机：A 续航好，B 佩戴轻。具体价格和库存以商品页为准。",
    "aftersale": "【演示】我是售后客服 Agent。按键失灵请先断电重启；仍未恢复请在订单页申请售后并附照片，我们安排检测或换新。",
    "logistics": "【演示】我是物流客服 Agent。现货一般 48 小时内发货，发货后可在订单页查看快递单号和进度。",
    "return_exchange": "【演示】我是退换货客服 Agent。签收 7 天内可无理由退货：订单页点“申请退货”，审核通过后寄回，验收后 1–3 个工作日退款。",
}


class FakeJEVClient:
    """关键词规则版路由：多组类别词同时命中时按优先级取第一组。"""

    def __init__(self, error: str | None = None):
        self.error = error

    def decide(self, question: str) -> RoutingDecision:
        if self.error:
            raise JEVError(self.error)
        hit = [
            key
            for key, words in CATEGORY_KEYWORDS.items()
            if any(word in question for word in words)
        ]
        shopping = bool(hit) or any(word in question for word in SHOPPING_INTENT_KEYWORDS)
        category = hit[0] if hit else "other"
        options = [*CATEGORY_KEYWORDS, "other"]
        if hit:
            probabilities = {key: (0.95 if key == category else 0.0125) for key in options}
        else:
            probabilities = {key: 0.2 for key in options}
        return RoutingDecision(
            is_shopping=0.99 if shopping else 0.02,
            category=category,
            confidence=0.95 if hit else 0.2,
            probabilities=probabilities,
            latency_ms=88.0,
            input_tokens=260,
        )


class FakeLLMClient:
    """按 Agent key 返回固定话术并记录调用次数。"""

    def __init__(self):
        self.calls: list[str] = []

    async def stream_reply(self, spec: AgentSpec, question: str) -> AsyncIterator[str]:
        self.calls.append(spec.key)
        text = FAKE_REPLIES[spec.key]
        for start in range(0, len(text), 4):
            yield text[start : start + 4]
```

- [ ] **Step 5: 实现路由图 `backend/graph.py`**

四个 Agent 在 `AGENTS` 里各自单独定义；`router` 写 `route` 事件，回复节点写 `agent` 与 `token` 事件。

```python
"""LangGraph 路由图：router（JEV）→ 条件边 → 四个类型 Agent / clarify / unknown。"""

from __future__ import annotations

import asyncio
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from jev_client import JEVError
from schemas import (
    AgentEvent,
    AgentSpec,
    ErrorEvent,
    JEVLike,
    LLMLike,
    RouteEvent,
    RoutingDecision,
)

# design.md §5.3：非购物相关 → unknown；类别不明或置信度不足 → clarify
SHOPPING_THRESHOLD = 0.5
CATEGORY_CONFIDENCE_THRESHOLD = 0.5

FIXED_NAME = "购物客服助手"  # clarify / unknown 两个固定回复节点的显示名
UNKNOWN_CATEGORY = "none"
UNKNOWN_TEXT = "抱歉，这个问题我不知道。我只处理购物相关的问题：售前咨询、售后、物流和退换货，您可以问问这些方面的内容。"
CLARIFY_CATEGORY = "other"
CLARIFY_TEXT = "您的问题看起来和购物有关，但我不太确定属于售前、售后、物流还是退换货，能再具体说一下吗？"

COMMON_RULES = """回答规则：
1. 只回答本职责范围内的问题；如果用户的问题其实属于售前咨询、售后支持、物流配送、退换货中的其他类别，用一句话说明并建议用户转对应渠道。
2. 你不掌握订单、库存、物流单号等实时数据；涉及具体订单状态时，请用户准备好订单号并联系人工客服，不要编造。
3. 用中文、纯文本（不要 Markdown 标记）回答，礼貌简洁，150 字以内；说明步骤时用「1. 2. 3.」分行。"""

# 四个类型 Agent 各自单独定义：类别键、显示名、职责各不相同，末尾共用同一段回答规则
AGENTS: dict[str, AgentSpec] = {
    "presale": AgentSpec(
        key="presale",
        name="售前客服 Agent",
        instructions=(
            "你是电商平台的售前客服 Agent，负责用户下单前的咨询：商品推荐、参数对比、"
            "价格与优惠活动、规格选择、下单流程。\n\n" + COMMON_RULES
        ),
    ),
    "aftersale": AgentSpec(
        key="aftersale",
        name="售后客服 Agent",
        instructions=(
            "你是电商平台的售后客服 Agent，负责商品购买后的使用支持：质量问题、故障排查、"
            "维修与保修政策、使用方法、投诉安抚。\n\n" + COMMON_RULES
        ),
    ),
    "logistics": AgentSpec(
        key="logistics",
        name="物流客服 Agent",
        instructions=(
            "你是电商平台的物流客服 Agent，负责发货与配送相关咨询：发货时间、快递进度的查询方式、"
            "配送时效、收货与签收问题、收货地址修改。\n\n" + COMMON_RULES
        ),
    ),
    "return_exchange": AgentSpec(
        key="return_exchange",
        name="退换货客服 Agent",
        instructions=(
            "你是电商平台的退换货客服 Agent，负责退货、换货、退款的政策与流程：申请条件、"
            "操作步骤、时效、退款进度的查询方式。\n\n" + COMMON_RULES
        ),
    ),
}


class GraphState(TypedDict):
    question: str
    decision: RoutingDecision | None  # JEV 失败时为 None
    node: str  # 命中的回复节点名；JEV 失败时为 END 的键名
    reply: str  # 累计回复


def resolve_target(decision: RoutingDecision) -> str:
    """路由规则（design.md §5.3），按顺序判断。"""
    if decision.is_shopping < SHOPPING_THRESHOLD:
        return "unknown"
    if decision.category == "other" or decision.confidence < CATEGORY_CONFIDENCE_THRESHOLD:
        return "clarify"
    return f"{decision.category}_agent"


def build_graph(jev: JEVLike, llm: LLMLike):
    """编译路由图。客户端由调用方注入：生产传真实客户端，MOCK_MODE 与测试传假客户端。"""

    async def router_node(state: GraphState) -> dict:
        writer = get_stream_writer()
        try:
            # JEV 客户端是同步 urllib，放进线程，不阻塞事件循环
            decision = await asyncio.to_thread(jev.decide, state["question"])
        except JEVError as exc:
            writer({"type": "error", **ErrorEvent(message=str(exc)).model_dump()})
            return {"decision": None, "node": END}
        target = resolve_target(decision)
        writer({"type": "route", **RouteEvent(**decision.model_dump(), target=target).model_dump()})
        return {"decision": decision, "node": target}

    def make_fixed_node(node_name: str, category: str, text: str):
        """clarify / unknown：固定话术，一次性写成一条 token，不调 LLM。"""

        async def fixed_node(state: GraphState) -> dict:
            writer = get_stream_writer()
            writer(
                {
                    "type": "agent",
                    **AgentEvent(node=node_name, name=FIXED_NAME, category=category).model_dump(),
                }
            )
            writer({"type": "token", "text": text})
            return {"reply": text}

        return fixed_node

    def make_agent_node(spec: AgentSpec):
        """按 AgentSpec 生成节点：入口发 agent 事件，之后逐增量发 token 事件。"""
        node_name = f"{spec.key}_agent"

        async def agent_node(state: GraphState) -> dict:
            writer = get_stream_writer()
            writer(
                {
                    "type": "agent",
                    **AgentEvent(node=node_name, name=spec.name, category=spec.key).model_dump(),
                }
            )
            parts: list[str] = []
            try:
                async for piece in llm.stream_reply(spec, state["question"]):
                    parts.append(piece)
                    writer({"type": "token", "text": piece})
            except Exception as exc:  # noqa: BLE001 — 模型失败以 error 事件落地，不让连接悬挂
                writer({"type": "error", "message": f"回复生成失败：{exc}"})
            return {"reply": "".join(parts)}

        return node_name, agent_node

    def route_by_decision(state: GraphState) -> str:
        return state["node"]

    builder = StateGraph(GraphState)
    builder.add_node("router", router_node)
    builder.add_node("unknown", make_fixed_node("unknown", UNKNOWN_CATEGORY, UNKNOWN_TEXT))
    builder.add_node("clarify", make_fixed_node("clarify", CLARIFY_CATEGORY, CLARIFY_TEXT))
    targets = {"unknown": "unknown", "clarify": "clarify", END: END}
    for spec in AGENTS.values():
        node_name, node = make_agent_node(spec)
        builder.add_node(node_name, node)
        targets[node_name] = node_name
    builder.add_edge(START, "router")
    builder.add_conditional_edges("router", route_by_decision, targets)
    for node_name in ("unknown", "clarify", *(f"{key}_agent" for key in AGENTS)):
        builder.add_edge(node_name, END)
    return builder.compile()
```

- [ ] **Step 6: 运行测试，确认通过**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
```

Expected: `24 passed`（前三个任务 13 个 + 本任务 11 个）。

- [ ] **Step 7: 运行 ruff**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m ruff check backend
```

Expected: `All checks passed!`。

- [ ] **Step 8: 提交**

```bash
git add backend/fakes.py backend/graph.py backend/tests/conftest.py backend/tests/test_graph.py
git commit -m "feat:week17 作业一 (4/7) 假客户端与 LangGraph 路由图" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 5: FastAPI 服务与 SSE

**Files:**
- Create: `backend/main.py`
- Modify: `backend/tests/conftest.py`（整体替换为下面的内容：新增 `client` fixture）
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `graph.build_graph`（Task 4）；`config.MOCK_MODE`、`config.QUESTION_MAX_LENGTH`、`config.BACKEND_DIR`、`config.JEV_URL`、`config.JEV_MODEL`、`config.jev_api_key()`、`config.llm_settings()`（Task 1）；`jev_client.JEVClient`（Task 2）；`llm_client.LLMClient`（Task 3）；`fakes.FakeJEVClient`、`fakes.FakeLLMClient`（Task 4）
- Produces:
  - `main.create_app(*, mock: bool | None = None, jev: JEVLike | None = None, llm: LLMLike | None = None) -> FastAPI`
  - HTTP：`POST /api/chat`（SSE：`route` / `agent` / `token` / `error` / `done`）、`GET /api/health` → `{"status": "ok", "mock": bool}`；`frontend/dist` 存在时 `GET /` 托管静态页
  - 启动命令：`uvicorn main:create_app --factory --app-dir backend --port 8001`
  - pytest fixture：`client`（演示模式应用的 `TestClient`）

- [ ] **Step 1: 给 `backend/tests/conftest.py` 增加 `client` fixture**

整体替换为：

```python
"""测试装配：固定注入假客户端，任何测试都不触网。"""

import pytest
from fastapi.testclient import TestClient

from fakes import FakeJEVClient, FakeLLMClient
from graph import build_graph
from main import create_app


@pytest.fixture
def fake_llm() -> FakeLLMClient:
    return FakeLLMClient()


@pytest.fixture
def graph(fake_llm):
    """假 JEV + 假 LLM 编译出的路由图。"""
    return build_graph(FakeJEVClient(), fake_llm)


@pytest.fixture
def client(fake_llm) -> TestClient:
    """演示模式应用；JEV / LLM 均为假客户端。"""
    return TestClient(create_app(mock=True, jev=FakeJEVClient(), llm=fake_llm))
```

- [ ] **Step 2: 写失败的测试 `backend/tests/test_api.py`**

```python
"""API：SSE 事件序列、输入校验、health；固定走演示模式（假客户端），不触网。"""

import json

from fakes import FakeJEVClient

EVENT_KEYS = {"presale", "aftersale", "logistics", "return_exchange", "other"}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """把 SSE 文本解析成 (event, data) 列表；兼容 \\n 与 \\r\\n 行尾。"""
    events: list[tuple[str, dict]] = []
    event, data = "", ""
    for line in text.splitlines():
        line = line.rstrip("\r")
        if not line:
            if event:
                events.append((event, json.loads(data) if data else {}))
            event, data = "", ""
            continue
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data += line[len("data:") :].strip()
    if event:
        events.append((event, json.loads(data) if data else {}))
    return events


def sse_post(client, question: str):
    response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


def test_chat_event_sequence_routes_to_agent(client) -> None:
    with client:
        events = sse_post(client, "我昨天下单的鞋子什么时候能发货？")

    names = [name for name, _ in events]
    assert names[0] == "route"
    assert names[1] == "agent"
    assert names[-1] == "done"
    assert "token" in names
    assert "error" not in names

    route = events[0][1]
    assert route["target"] == "logistics_agent"
    assert route["is_shopping"] >= 0.5
    assert set(route["probabilities"]) == EVENT_KEYS
    agent = events[1][1]
    assert agent == {"node": "logistics_agent", "name": "物流客服 Agent", "category": "logistics"}
    reply = "".join(data["text"] for name, data in events if name == "token")
    assert reply.startswith("【演示】我是物流客服 Agent")


def test_chat_non_shopping_question_answers_unknown(client) -> None:
    with client:
        events = sse_post(client, "今天天气怎么样？")

    route = events[0][1]
    assert route["target"] == "unknown"
    assert route["is_shopping"] < 0.5
    reply = "".join(data["text"] for name, data in events if name == "token")
    assert "不知道" in reply


def test_chat_jev_failure_reports_error_then_done(fake_llm) -> None:
    from fastapi.testclient import TestClient

    from main import create_app

    app = create_app(mock=True, jev=FakeJEVClient(error="JEV 请求失败（HTTP 503）"), llm=fake_llm)
    with TestClient(app) as client:
        events = sse_post(client, "今天天气怎么样？")

    assert [name for name, _ in events] == ["error", "done"]
    assert "503" in events[0][1]["message"]


def test_blank_question_rejected(client) -> None:
    with client:
        response = client.post("/api/chat", json={"question": "   "})
    assert response.status_code == 422


def test_overlong_question_rejected(client) -> None:
    with client:
        response = client.post("/api/chat", json={"question": "买" * 501})
    assert response.status_code == 422


def test_question_is_trimmed_before_routing(client) -> None:
    with client:
        events = sse_post(client, "  我昨天下单的鞋子什么时候能发货？  ")

    assert events[0][1]["target"] == "logistics_agent"


def test_health_reports_mock_mode(client) -> None:
    with client:
        body = client.get("/api/health").json()
    assert body == {"status": "ok", "mock": True}
```

- [ ] **Step 3: 运行测试，确认它失败**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend/tests/test_api.py -q
```

Expected: `ModuleNotFoundError: No module named 'main'`。

- [ ] **Step 4: 实现 `backend/main.py`**

```python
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
```

- [ ] **Step 5: 运行测试，确认通过**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
```

Expected: `31 passed`。

- [ ] **Step 6: 运行 ruff**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m ruff check backend
```

Expected: `All checks passed!`。

- [ ] **Step 7: 提交**

```bash
git add backend/main.py backend/tests/conftest.py backend/tests/test_api.py
git commit -m "feat:week17 作业一 (5/7) FastAPI 服务与 SSE" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 6: 前端聊天页

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/vite.config.js`
- Create: `frontend/index.html`
- Create: `frontend/src/main.js`
- Create: `frontend/src/api.js`
- Create: `frontend/src/components/ChatMessage.vue`
- Create: `frontend/src/App.vue`
- Generated（要入库）: `frontend/pnpm-lock.yaml`
- Generated（不入库）: `frontend/node_modules/`、`frontend/dist/`

**Interfaces:**
- Consumes: `POST /api/chat` 与 `GET /api/health` 的 SSE 协议（Task 5）
- Produces:
  - `api.chatStream(question: string, onEvent: ({event, data}) => void, signal?: AbortSignal): Promise<void>`
  - `api.fetchHealth(): Promise<{status: string, mock: boolean}>`
  - 消息模型（`App.vue` 维护，`ChatMessage.vue` 渲染）：`{role: 'user' | 'assistant', text, pending, agentName, category, route, error, done}`
  - 页面：http://localhost:5173（dev）或 http://127.0.0.1:8001（构建后由后端托管）

- [ ] **Step 1: 创建前端壳**

`frontend/package.json`：

```json
{
  "name": "shopping-bot-web",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "element-plus": "^2.9.0",
    "vue": "^3.5.0"
  },
  "devDependencies": {
    "@vitejs/plugin-vue": "^5.2.0",
    "vite": "^6.0.0"
  }
}
```

`frontend/vite.config.js`（dev server 把 `/api` 代理到后端 8001，避免跨域）：

```javascript
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// 后端 FastAPI 固定 8001（8000 常被占用），dev server 用 proxy 转发避免跨域
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8001",
        changeOrigin: true,
      },
    },
  },
});
```

`frontend/index.html`：

```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>购物客服对话机器人</title>
  </head>
  <body>
    <div id="app"></div>
    <script type="module" src="/src/main.js"></script>
  </body>
</html>
```

`frontend/src/main.js`：

```javascript
import { createApp } from "vue";
import ElementPlus from "element-plus";
import "element-plus/dist/index.css";
import App from "./App.vue";

createApp(App).use(ElementPlus).mount("#app");
```

- [ ] **Step 2: 实现 SSE 客户端 `frontend/src/api.js`**

浏览器 `EventSource` 只支持 GET，而 `/api/chat` 是 POST，所以用 `fetch` + `ReadableStream` 手动解析 SSE。

```javascript
/**
 * 后端 SSE 客户端。
 *
 * 浏览器 EventSource 只支持 GET，而 /api/chat 是 POST，所以用 fetch + ReadableStream
 * 手动解析 SSE 文本（按空行分块，解析 event: / data: 行），逐事件上抛给 onEvent。
 */

/**
 * @param {string} question
 * @param {(event: {event: string, data: any}) => void} onEvent
 * @param {AbortSignal} [signal]
 */
export async function chatStream(question, onEvent, signal) {
  const resp = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`HTTP ${resp.status}`);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const handleBlock = (block) => {
    let event = "";
    let data = "";
    for (const rawLine of block.split(/\r?\n/)) {
      if (rawLine.startsWith("event:")) event = rawLine.slice(6).trim();
      else if (rawLine.startsWith("data:")) data += rawLine.slice(5).trim();
    }
    if (!event) return;
    let parsed = {};
    try {
      parsed = data ? JSON.parse(data) : {};
    } catch {
      parsed = { text: data };
    }
    onEvent({ event, data: parsed });
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // SSE 块分隔兼容 \n\n 与 \r\n\r\n（不同代理 / 客户端行尾不一致）
    const sep = /\r?\n\r?\n/;
    let match;
    while ((match = sep.exec(buffer))) {
      const block = buffer.slice(0, match.index);
      buffer = buffer.slice(match.index + match[0].length);
      if (block.trim()) handleBlock(block);
    }
  }
  if (buffer.trim()) handleBlock(buffer);
}

/** 读取服务健康信息；mock=true 表示后端运行在演示模式（未调用任何模型）。 */
export async function fetchHealth() {
  const resp = await fetch("/api/health");
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}
```

- [ ] **Step 3: 实现单条消息组件 `frontend/src/components/ChatMessage.vue`**

助手气泡：标题是命中的 Agent 显示名，旁边是类别标签，正文是纯文本（`pre-wrap`），底部小字是路由结果，悬停显示全部概率。

```vue
<script setup>
import { computed } from "vue";

/**
 * 单条消息。用户消息只有 text；助手消息额外带 agentName / category（agent 事件）、
 * route（route 事件）、error、done。text 由父组件的打字机定时器从 pending 逐字移入。
 */
const props = defineProps({
  message: { type: Object, required: true },
});

const CATEGORY_TAGS = {
  presale: { label: "售前", type: "primary" },
  aftersale: { label: "售后", type: "warning" },
  logistics: { label: "物流", type: "success" },
  return_exchange: { label: "退换货", type: "primary", color: "#8b5cf6" },
  other: { label: "待澄清", type: "info" },
  none: { label: "非购物", type: "info" },
};

const tag = computed(() => CATEGORY_TAGS[props.message.category] || CATEGORY_TAGS.other);
const tagStyle = computed(() => (tag.value.color ? { color: "#ffffff" } : {}));

const routeText = computed(() => {
  const route = props.message.route;
  if (!route) return "";
  const ms = Math.round(route.latency_ms);
  if (route.target === "unknown") {
    return `路由：非购物（相关度 ${route.is_shopping.toFixed(2)}） · ${ms} ms`;
  }
  if (route.target === "clarify") return `路由：待澄清 · ${ms} ms`;
  return `路由：${tag.value.label} · 置信度 ${route.confidence.toFixed(2)} · ${ms} ms`;
});

const probabilityText = computed(() => {
  const probabilities = props.message.route?.probabilities || {};
  return Object.entries(probabilities)
    .map(([key, value]) => `${key}：${value.toFixed(2)}`)
    .join("　");
});
</script>

<template>
  <div class="message" :class="message.role">
    <div class="bubble">
      <template v-if="message.role === 'assistant'">
        <div v-if="message.agentName" class="meta">
          <span class="agent-name">{{ message.agentName }}</span>
          <el-tag :type="tag.type" :color="tag.color" :style="tagStyle" size="small">{{ tag.label }}</el-tag>
        </div>
        <div class="text">{{ message.text }}<span v-if="message.pending || !message.done" class="cursor">▌</span></div>
        <div v-if="message.error" class="error">{{ message.error }}</div>
        <el-tooltip v-if="routeText" :content="probabilityText" placement="top">
          <div class="route">{{ routeText }}</div>
        </el-tooltip>
      </template>
      <div v-else class="text">{{ message.text }}</div>
    </div>
  </div>
</template>

<style scoped>
.message {
  display: flex;
  margin: 12px 0;
}
.message.user {
  justify-content: flex-end;
}
.bubble {
  max-width: 78%;
  padding: 10px 14px;
  border-radius: 12px;
  line-height: 1.7;
}
.message.user .bubble {
  background: #409eff;
  color: #fff;
}
.message.assistant .bubble {
  background: #f4f4f5;
  color: #303133;
}
.meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}
.agent-name {
  font-weight: 600;
  font-size: 13px;
}
.text {
  white-space: pre-wrap;
  word-break: break-word;
}
.cursor {
  color: #409eff;
}
.error {
  margin-top: 6px;
  color: #f56c6c;
  font-size: 13px;
}
.route {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
  cursor: default;
}
</style>
```

- [ ] **Step 4: 实现页面 `frontend/src/App.vue`**

`send()` 把 SSE 事件写进当前助手消息；打字机定时器每个 tick 处理"所有"还有缓冲的消息——否则上一条没打完就发下一条时，它的缓冲会永远卡住。

```vue
<script setup>
import { nextTick, onBeforeUnmount, onMounted, reactive, ref } from "vue";

import { chatStream, fetchHealth } from "./api.js";
import ChatMessage from "./components/ChatMessage.vue";

const SAMPLE_QUESTIONS = [
  { label: "售前示例", text: "想买一款 500 元以内的蓝牙耳机，有什么推荐？" },
  { label: "售后示例", text: "刚买的电饭煲按键失灵了，怎么办？" },
  { label: "物流示例", text: "我昨天下单的鞋子什么时候能发货？" },
  { label: "退换货示例", text: "买了七天的外套想退货，怎么申请？" },
  { label: "无关问题", text: "今天天气怎么样？" },
];

const messages = reactive([]);
const input = ref("");
const sending = ref(false);
const mockMode = ref(false);
const listRef = ref(null);
let typewriter = null;

onMounted(async () => {
  try {
    mockMode.value = Boolean((await fetchHealth()).mock);
  } catch {
    mockMode.value = false;
  }
});

onBeforeUnmount(() => clearInterval(typewriter));

async function scrollToEnd() {
  await nextTick();
  const list = listRef.value;
  if (list) list.scrollTop = list.scrollHeight;
}

/**
 * 打字机：每 30 ms 给每条还有缓冲的助手消息释放 2 个字。
 * 定时器是全局一个，但每 tick 处理“所有”消息——否则上一条还没打完就发下一条时，
 * 它的缓冲会永远卡住。全部释放完且不在发送中则停。
 */
function startTypewriter() {
  clearInterval(typewriter);
  typewriter = setInterval(() => {
    const typing = messages.filter((m) => m.role === "assistant" && m.pending);
    for (const message of typing) {
      message.text += message.pending.slice(0, 2);
      message.pending = message.pending.slice(2);
    }
    if (typing.length) scrollToEnd();
    else if (!sending.value) {
      clearInterval(typewriter);
      typewriter = null;
    }
  }, 30);
}

function onEnter(event) {
  if (event.isComposing) return; // 中文输入法选词的回车不发送
  event.preventDefault();
  send();
}

async function send(text) {
  const question = (text ?? input.value).trim();
  if (!question || sending.value) return;
  input.value = "";
  messages.push({ role: "user", text: question });
  const reply = reactive({
    role: "assistant",
    text: "",
    pending: "",
    agentName: "",
    category: "",
    route: null,
    error: "",
    done: false,
  });
  messages.push(reply);
  sending.value = true;
  startTypewriter();
  scrollToEnd();
  try {
    await chatStream(question, ({ event, data }) => {
      if (event === "route") reply.route = data;
      else if (event === "agent") {
        reply.agentName = data.name;
        reply.category = data.category;
      } else if (event === "token") reply.pending += data.text;
      else if (event === "error") reply.error = data.message;
      else if (event === "done") reply.done = true;
    });
  } catch (err) {
    reply.error = `请求失败：${err.message}`;
  } finally {
    reply.done = true;
    sending.value = false;
  }
}
</script>

<template>
  <div class="page">
    <header class="header">
      <div>
        <h1>购物客服对话机器人</h1>
        <p class="subtitle">JEV 决策模型先判断是否购物相关并分类，售前 / 售后 / 物流 / 退换货四个 Agent 分别回复；非购物问题回答“不知道”。</p>
      </div>
      <el-tag v-if="mockMode" type="warning" effect="dark">演示模式：假数据，未调用模型</el-tag>
    </header>

    <main ref="listRef" class="chat">
      <el-empty v-if="!messages.length" description="问一个购物相关的问题，或点下面的示例" />
      <ChatMessage v-for="(message, index) in messages" :key="index" :message="message" />
    </main>

    <footer class="composer">
      <div class="samples">
        <el-button
          v-for="sample in SAMPLE_QUESTIONS"
          :key="sample.label"
          size="small"
          round
          plain
          :disabled="sending"
          :title="sample.text"
          @click="send(sample.text)"
        >
          {{ sample.label }}
        </el-button>
      </div>
      <div class="input-row">
        <el-input
          v-model="input"
          type="textarea"
          :autosize="{ minRows: 1, maxRows: 3 }"
          maxlength="500"
          placeholder="输入购物相关的问题，回车发送（单轮：每条消息独立路由）"
          :disabled="sending"
          @keydown.enter.exact="onEnter"
        />
        <el-button type="primary" :loading="sending" :disabled="!input.trim()" @click="send()">发送</el-button>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  max-width: 860px;
  margin: 0 auto;
  padding: 16px 20px;
  box-sizing: border-box;
}
.header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
h1 {
  margin: 0;
  font-size: 20px;
}
.subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: #606266;
}
.chat {
  flex: 1;
  overflow-y: auto;
  padding: 8px 0;
}
.composer {
  border-top: 1px solid #ebeef5;
  padding-top: 12px;
}
.samples {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.input-row {
  display: flex;
  gap: 10px;
  align-items: flex-end;
}
</style>
```

- [ ] **Step 5: 安装依赖**

```bash
cd frontend
PATH=~/.nvs/default/bin:$PATH pnpm install
cd ..
```

Expected: 生成 `frontend/pnpm-lock.yaml` 与 `frontend/node_modules/`，输出 `Done in …`。若 registry 不通，改用 `pnpm install --prefer-offline`（本机 pnpm store 里已有同版本包）。

- [ ] **Step 6: 构建**

```bash
cd frontend
PATH=~/.nvs/default/bin:$PATH pnpm build
cd ..
```

Expected: 末行 `✓ built in …`，生成 `frontend/dist/index.html`。出现 `Some chunks are larger than 500 kB` 警告是正常的（element-plus 整包引入，与 week13 / week15 一致）。

- [ ] **Step 7: 演示模式冒烟——起服务**

用 8019 端口做冒烟，避开日常端口；**必须带 `MOCK_MODE=1`**。

```bash
PY=/opt/miniconda3/envs/py312/bin/python
MOCK_MODE=1 $PY -m uvicorn main:create_app --factory --app-dir backend --port 8019 --log-level warning
```

让它在前台或后台持续运行，完成 Step 8–11 后再停掉（Ctrl-C，或 `kill` 掉该进程）。

- [ ] **Step 8: 冒烟——health、SSE、静态页**

```bash
curl -s http://127.0.0.1:8019/api/health
curl -sN -X POST http://127.0.0.1:8019/api/chat -H 'Content-Type: application/json' -d '{"question":"我昨天下单的鞋子什么时候能发货？"}' | head -8
curl -s -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:8019/
```

Expected:
- 第一条输出 `{"status":"ok","mock":true}`
- 第二条依次输出 `event: route`（`"target": "logistics_agent"`）、`event: agent`（`"name": "物流客服 Agent"`）、若干 `event: token`
- 第三条输出 `HTTP 200`

- [ ] **Step 9: 冒烟——用真实 SSE 字节流跑一遍 `api.js` 解析器**

一次性脚本放 `/tmp`，不入库。

```bash
cat > /tmp/w17_parser_check.mjs <<'EOF'
const realFetch = globalThis.fetch;
globalThis.fetch = (url, options) => realFetch("http://127.0.0.1:8019" + url, options);
const { chatStream, fetchHealth } = await import(process.argv[2]);
console.log("health:", JSON.stringify(await fetchHealth()));
const events = [];
let reply = "";
await chatStream("我的订单有问题", ({ event, data }) => {
  events.push(event);
  if (event === "token") reply += data.text;
  if (event === "route") console.log("route:", data.category, data.target);
});
console.log("events:", events.join(","));
console.log("reply:", reply);
EOF
PATH=~/.nvs/default/bin:$PATH node /tmp/w17_parser_check.mjs "$PWD/frontend/src/api.js"
```

Expected:

```text
health: {"status":"ok","mock":true}
route: other clarify
events: route,agent,token,done
reply: 您的问题看起来和购物有关，但我不太确定属于售前、售后、物流还是退换货，能再具体说一下吗？
```

- [ ] **Step 10: 冒烟——无头浏览器截图确认页面可渲染**

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --hide-scrollbars \
  --window-size=1000,760 --virtual-time-budget=8000 --run-all-compositor-stages-before-draw \
  --screenshot=/tmp/w17-ui.png http://127.0.0.1:8019/
```

然后查看 `/tmp/w17-ui.png`。Expected（全部满足才算通过）：
- 左上标题"购物客服对话机器人"与一行说明
- 右上橙色标记"演示模式：假数据，未调用模型"
- 中间空状态提示"问一个购物相关的问题，或点下面的示例"
- 底部五个示例按钮（售前示例 / 售后示例 / 物流示例 / 退换货示例 / 无关问题）、输入框、"发送"按钮

`--run-all-compositor-stages-before-draw` 不能省：没有它，截图会抓在标签进场动画的第一帧（透明），看起来像"演示模式"标记没显示。

- [ ] **Step 11: 停掉冒烟服务并确认没有多余文件入库**

停掉 Step 7 的服务，然后：

```bash
git status --short
git check-ignore -q frontend/node_modules/x && echo node_modules-ignored
git check-ignore -q frontend/dist/index.html && echo dist-ignored
```

Expected: `git status` 只列出 `frontend/` 下尚未跟踪的源码与 `pnpm-lock.yaml`；后两行分别输出 `node_modules-ignored`、`dist-ignored`。

- [ ] **Step 12: 提交**

```bash
git add frontend/package.json frontend/pnpm-lock.yaml frontend/vite.config.js frontend/index.html frontend/src/main.js frontend/src/api.js frontend/src/components/ChatMessage.vue frontend/src/App.vue
git commit -m "feat:week17 作业一 (6/7) 前端聊天页" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 7: README、环境变量示例与收尾核对

**Files:**
- Create: `README.md`
- Create: `.env.example`
- Modify: `design.md:5`（只改状态行）

**Interfaces:**
- Consumes: 前六个任务的全部产物
- Produces: 给批阅者看的运行说明；`.env.example`（不含真实值）

- [ ] **Step 1: 创建 `.env.example`**

```text
# 复制为 .env 后按需填写；也可以不建本文件，沿用上级 邓帅/.env
# （后端从 backend/ 逐级向上合并每一级 .env，近的覆盖远的，进程环境变量优先）。

# Agent 回复用（OpenAI 兼容接口）
API_KEY=
BASE_URL=
BASE_MODEL=

# JEV（千问AI平台决策模型）用；留空则回退 API_KEY
DASHSCOPE_API_KEY=
JEV_URL=https://maas.qianwenaiapi.com/compatible-mode/v1/systemone
JEV_MODEL=decision-model

# 1 = 演示模式：不调用任何模型，用假客户端离线运行
MOCK_MODE=0
```

- [ ] **Step 2: 写 `README.md`**

下面的 mermaid 图就是 `draw_mermaid()` 的真实输出（Step 3 会核对）。

````markdown
# week17 作业一 · 购物客服对话机器人

> **作业原文**：基于 jev（阿里云云端）构建如下的对话机器人——用户可以输入购物相关的提问，如果提问不是购物相关的，则回答不知道；如果提问购物相关，需要判断为售前 / 售后 / 物流 / 退换货类型；为每个购物提问的类型单独定义 Agent 进行回复。
>
> **接口**：<https://platform.qianwenai.com/docs/api-reference/decision-model-api>

"jev" 即千问AI平台的**决策模型** `decision-model`（TypeSafe System One）：一次请求携带业务 `state` 与若干 typed 问题（`choice` / `noul` / `score`），返回选项、概率分布与置信度，**不生成文本**。本项目用它做路由，回复由四个 LangGraph Agent 节点生成。

- 设计文档：[design.md](design.md)
- 实施计划：[plan.md](plan.md)

## 架构

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	router(router)
	unknown(unknown)
	clarify(clarify)
	presale_agent(presale_agent)
	aftersale_agent(aftersale_agent)
	logistics_agent(logistics_agent)
	return_exchange_agent(return_exchange_agent)
	__end__([<p>__end__</p>]):::last
	__start__ --> router;
	router -.-> __end__;
	router -.-> aftersale_agent;
	router -.-> clarify;
	router -.-> logistics_agent;
	router -.-> presale_agent;
	router -.-> return_exchange_agent;
	router -.-> unknown;
	aftersale_agent --> __end__;
	clarify --> __end__;
	logistics_agent --> __end__;
	presale_agent --> __end__;
	return_exchange_agent --> __end__;
	unknown --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| 节点 | 职责 |
|---|---|
| `router` | 调 JEV，一次前向回答两个问题：是否购物相关（`noul`）、四分类（`choice`） |
| `presale_agent` | 售前客服 Agent：推荐、参数对比、价格优惠、下单流程 |
| `aftersale_agent` | 售后客服 Agent：质量问题、故障排查、维修保修、投诉安抚 |
| `logistics_agent` | 物流客服 Agent：发货时间、快递进度、配送时效、收货签收 |
| `return_exchange_agent` | 退换货客服 Agent：退货 / 换货 / 退款政策与流程 |
| `clarify` | 购物相关但类别不明 → 固定话术请用户说明类别 |
| `unknown` | 非购物相关 → 固定话术"不知道"（不调 LLM） |

四个 Agent 在 `backend/graph.py` 的 `AGENTS` 中各自单独定义（类别键、显示名、各自的 system prompt），末尾共用同一段回答规则。

## JEV 路由

`backend/jev_client.py` 向 `JEV_URL`（默认 `https://maas.qianwenaiapi.com/compatible-mode/v1/systemone`）发一次请求，同时问两个问题：

```json
{
  "model": "decision-model",
  "state": { "user_question": "我上周买的耳机什么时候能到？" },
  "questions": {
    "is_shopping": { "type": "noul", "instructions": "用户的问题是否与购物相关？……" },
    "category": {
      "type": "choice",
      "instructions": "若与购物相关，用户的问题属于哪一类？按问题的主要意图判断。",
      "criteria": {
        "presale": "售前：商品推荐、参数对比、价格优惠、下单前的咨询",
        "aftersale": "售后：商品质量问题、使用故障、维修、投诉",
        "logistics": "物流：发货进度、快递到哪了、配送时间、收货",
        "return_exchange": "退换货：退货、换货、退款进度与政策",
        "other": "其他或无法判断"
      }
    }
  }
}
```

| 条件（按顺序判断） | 去向 |
|---|---|
| `is_shopping < 0.5` | `unknown` |
| `category == "other"` 或 `confidence < 0.5` | `clarify` |
| `category` 为四类之一 | 同名 Agent 节点 |

JEV 调用失败（网络错误 / 超时 / 5xx 重试一次，4xx 不重试）时返回 `error` 事件，**不用 LLM 兜底分类**。

## SSE 协议

`POST /api/chat`，请求体 `{"question": "…"}`（1–500 字），响应 `text/event-stream`：

| event | data | 时机 |
|---|---|---|
| `route` | `{is_shopping, category, confidence, probabilities, latency_ms, input_tokens, target}` | JEV 返回后，一定早于 `agent` |
| `agent` | `{node, name, category}` | 进入回复节点 |
| `token` | `{text}` | 回复增量 |
| `done` | `{}` | 流结束，无论成败 |
| `error` | `{message}` | JEV / LLM 失败或内部异常 |

`GET /api/health` 返回 `{"status": "ok", "mock": true|false}`。

## 运行

依赖：后端用 conda 环境 py312（见 `requirements.txt`，均已安装）；前端 Vue 3.5 + element-plus + Vite 6，包管理用 pnpm（node 20）。

配置：可把 `.env.example` 复制为 `.env` 填写，也可以沿用上级 `邓帅/.env`——后端从 `backend/` 逐级向上合并每一级 `.env`（近的覆盖远的，进程环境变量优先）。JEV 的密钥取 `DASHSCOPE_API_KEY`，没有则回退 `API_KEY`。

**方式一：前后端分开（开发）**

```bash
# 终端 1 —— 后端（8000 常被占用，固定用 8001）
cd 邓帅/week17/作业一
/opt/miniconda3/envs/py312/bin/python -m uvicorn main:create_app --factory --app-dir backend --port 8001

# 终端 2 —— 前端 dev server（/api 代理到 8001）
cd 邓帅/week17/作业一/frontend
PATH=~/.nvs/default/bin:$PATH pnpm install
PATH=~/.nvs/default/bin:$PATH pnpm dev
# 浏览器打开 http://localhost:5173
```

**方式二：只起后端**

```bash
cd 邓帅/week17/作业一/frontend
PATH=~/.nvs/default/bin:$PATH pnpm install && PATH=~/.nvs/default/bin:$PATH pnpm build
cd ..
/opt/miniconda3/envs/py312/bin/python -m uvicorn main:create_app --factory --app-dir backend --port 8001
# 浏览器打开 http://127.0.0.1:8001
```

**演示模式**（不调用任何模型、不产生费用）：启动时加 `MOCK_MODE=1`，后端换用关键词规则的假 JEV 与固定话术的假 LLM，页面右上角显示"演示模式"标记。

```bash
MOCK_MODE=1 /opt/miniconda3/envs/py312/bin/python -m uvicorn main:create_app --factory --app-dir backend --port 8001
curl -N -X POST localhost:8001/api/chat -H 'Content-Type: application/json' \
  -d '{"question":"我昨天下单的鞋子什么时候能发货？"}'
```

## 测试

全部离线（假 JEV / 假 LLM 客户端），不产生费用：

```bash
cd 邓帅/week17/作业一
/opt/miniconda3/envs/py312/bin/python -m pytest backend -q     # 31 passed
/opt/miniconda3/envs/py312/bin/python -m ruff check backend     # All checks passed!
cd frontend && PATH=~/.nvs/default/bin:$PATH pnpm build
```

| 测试文件 | 覆盖 |
|---|---|
| `test_config.py` | `.env` 逐级合并（近的覆盖远的、空值不遮蔽）、取值优先级、`MOCK_MODE` 真值 |
| `test_jev_client.py` | 请求体（`state` + 两个问题）、响应解析、4xx 不重试、5xx / 网络错误重试一次 |
| `test_llm_client.py` | 只取 `delta.content`，忽略 `reasoning_content` 与空块 |
| `test_graph.py` | 四类各路由到对应 Agent、`clarify`、`unknown`（不调 LLM）、JEV 失败、LLM 失败 |
| `test_api.py` | SSE 事件序列、输入裁剪与 422、`/api/health` |

## 截图

真实运行（非演示模式）的截图，文件名约定：

| 文件 | 场景 |
|---|---|
| `screenshots/01-售前.png` | "想买一款 500 元以内的蓝牙耳机，有什么推荐？" → 售前客服 Agent |
| `screenshots/02-售后.png` | "刚买的电饭煲按键失灵了，怎么办？" → 售后客服 Agent |
| `screenshots/03-物流.png` | "我昨天下单的鞋子什么时候能发货？" → 物流客服 Agent |
| `screenshots/04-退换货.png` | "买了七天的外套想退货，怎么申请？" → 退换货客服 Agent |
| `screenshots/05-不知道.png` | "今天天气怎么样？" → 非购物，回答"不知道" |

## 设计取舍

- **单轮**：每条消息独立路由与回复，不带对话历史；路由依据当前消息，最可解释。
- **决策与生成分离**：JEV 只做判断不生成文本；唯一生成文本的地方是四个 Agent 节点。JEV 不可用时明确报错，不用 LLM 替代判断。
- **图只接收注入的客户端**：`build_graph(jev, llm)` 不读环境变量，这是"开发测试零真实请求"的结构保证。
- **纯文本回复**：Agent 被要求不使用 Markdown，前端按纯文本渲染，不引入 marked。
- 与作业二共用同一 JEV 端点与配置名（`JEV_URL` / `JEV_MODEL`，密钥 `DASHSCOPE_API_KEY` 回退 `API_KEY`）。

````

- [ ] **Step 3: 核对 README 的 mermaid 与代码一致**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY - <<'EOF'
import pathlib
import sys

sys.path.insert(0, "backend")
from fakes import FakeJEVClient, FakeLLMClient
from graph import build_graph

actual = build_graph(FakeJEVClient(), FakeLLMClient()).get_graph().draw_mermaid().strip()
readme = pathlib.Path("README.md").read_text(encoding="utf-8")
tick = "`" * 3
block = readme.split(tick + "mermaid\n", 1)[1].split(tick, 1)[0].strip()
print("mermaid 一致" if block == actual else "mermaid 不一致，请把 README 的 mermaid 块替换为：\n" + actual)
EOF
```

Expected: 输出 `mermaid 一致`。不一致时，把打印出来的内容原样替换 README 里 ` ```mermaid ` 代码块后再核对一次。

- [ ] **Step 4: 更新 `design.md` 状态行**

把 `design.md` 第 5 行

```markdown
> 状态:**设计已评审通过,待写实施计划** · 2026-12-09
```

改为

```markdown
> 状态:**已实施（离线验证通过），待真实验收截图** · 2026-12-09
```

只改这一行。

- [ ] **Step 5: 全量验证**

```bash
PY=/opt/miniconda3/envs/py312/bin/python
$PY -m pytest backend -q
$PY -m ruff check backend
cd frontend && PATH=~/.nvs/default/bin:$PATH pnpm build; cd ..
```

Expected: `31 passed`；`All checks passed!`；`✓ built in …`。

- [ ] **Step 6: 提交**

```bash
git add README.md .env.example design.md
git commit -m "feat:week17 作业一 (7/7) README 与环境变量示例" -m "Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

- [ ] **Step 7: 汇报并移交**

**不要自行做下面任何一件事**：真实模式运行、截图、压缩提交、push。执行：

```bash
git log --oneline -9
git status --short
```

然后向用户汇报：`git log` 中本计划的 7 个工作提交、`git status` 里仅剩未跟踪的 `../readme.md`（week17 作业原文，约定与作业一一起提交）、离线验证结果（31 passed / ruff 全绿 / 构建通过）。接下来由用户决定：

1. **真实验收**：不带 `MOCK_MODE` 按 README 启动，跑五条示例并按 README 的文件名截图放入 `screenshots/`；
2. **最终提交**：是否把 7 个工作提交压缩成一个 `feat:week17 作业一 …`，并连同 `screenshots/` 与 `../readme.md` 一起提交。

---

## 实施记录（2026-12-09，subagent-driven-development）

全部 7 个任务按本计划执行完毕，每个任务经过独立的 spec 合规 + 代码质量审查，最后做了全分支终审（结论：可合并）。与计划正文之间的差异只有下面这些，代码为准：

| 来源 | 差异 | 处理 |
|---|---|---|
| Task 1 | `config.py` 的 `def is_mock_mode` 前缺两个空行 | 已补；本文件已同步 |
| Task 2 / 3 | 测试文件里 3 行超过 100 字符 | 已折行；本文件已同步 |
| Task 4 | `test_graph.py` 一条断言 107 字符 | 拆成两行；本文件已同步 |
| 终审加固 `7708ba5` | LLM 客户端 60 秒超时；Agent 失败写服务端日志；JEV 截断读纳入重试、`usage` 为 null 的缺省；路由脚注标签取 `route.category`；无 `done` 的断流提示；`.gitignore` 增加 `.env`、`__pycache__/`、`.pytest_cache/`；新增 2 个离线测试（共 33 个） | 代码为准；design.md §7 / §11 / §12 已同步 |

提交序列（均在 main，未 push）：`4ce5105` `80e6cbd` `4d89f37` `a0850d4` `beed831`(计划勘误) `3bdbf16` `97b07aa` `a3f7258` `32da1dc` `7708ba5`。真实验收截图与最终提交方式待用户决定。
