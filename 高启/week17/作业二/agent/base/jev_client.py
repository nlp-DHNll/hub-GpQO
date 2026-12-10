"""JEV provider client and transport primitives without product evaluation rules."""
import json
import urllib.error
import urllib.request

from pydantic import ValidationError

from config import _setting
from models import JEVInterviewState, JEVQuestionDefinition, JEVRequest, JEVResponse


class JEVClient:
    """Send typed requests to a JEV-compatible decision endpoint."""

    def __init__(self, *, url: str, model: str, timeout: float = 30):
        self.url = url
        self.model = model
        self.timeout = timeout
        # 默认保留系统代理；本机代理无法访问 JEV 时可显式选择直连，不自动重试。
        self.use_proxy = _setting("JEV_USE_PROXY", "true").strip().lower() not in {"false", "0", "no"}

    def request(self, *, state, questions: dict[str, JEVQuestionDefinition], api_key: str):
        """Return a validated provider response and empty error, or an error message."""
        if not self.url or not self.model:
            return None, "缺少 JEV_URL 或 JEV_MODEL 配置"
        request_model = JEVRequest(
            model=self.model,
            state=JEVInterviewState.model_validate(state),
            questions=questions,
        )
        # 定位 ID 属于本地复盘协议，不扩展供应商既有转写输入字段。
        body = json.dumps(request_model.model_dump(mode="json", exclude_unset=True,
            exclude={"state": {"transcript": {"__all__": {"id"}}}}), ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=body,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            open_request = (urllib.request.urlopen if self.use_proxy else
                            urllib.request.build_opener(urllib.request.ProxyHandler({})).open)
            with open_request(request, timeout=self.timeout) as response:
                payload = JEVResponse.model_validate(json.loads(response.read().decode("utf-8")))
                return payload, ""
        except urllib.error.HTTPError as exc:
            details = exc.read(1500).decode("utf-8", errors="replace")
            return None, f"JEV 请求失败（HTTP {exc.code}）：{details}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, ValueError, ValidationError) as exc:
            return None, f"JEV 请求失败：{exc}"
