"""Access-sign checks shared by the HTTP middleware and the audio WebSocket."""
import hmac

from config import ENV

SIGN_COOKIE = "_sign"
SIGN_HEADER = "x-access-sign"
SIGN_QUERY = "sign"


def required_sign() -> str:
    """读取访问口令；为空表示未启用访问限制。"""
    return str(ENV.get("ACCESS_SIGN", "")).strip()


def sign_matches(candidate) -> bool:
    """常量时间比较口令，避免通过响应时间推断正确值。"""
    required = required_sign()
    if not required:
        return True
    if candidate is None:
        return False
    return hmac.compare_digest(str(candidate).strip().encode("utf-8"), required.encode("utf-8"))


def is_api_path(path: str) -> bool:
    """只保护 API；静态页面与资源公开，口令通过页面 query 写入 cookie。"""
    normalized = path
    if normalized.startswith("/voice-interview/"):
        normalized = normalized[len("/voice-interview"):]
    return normalized == "/api" or normalized.startswith("/api/")


def is_authorized(connection) -> bool:
    """HTTP 请求与 WebSocket 握手统一支持 cookie、请求头与 query 三种口令。"""
    if not required_sign():
        return True
    for candidate in (
        connection.cookies.get(SIGN_COOKIE),
        connection.headers.get(SIGN_HEADER),
        connection.query_params.get(SIGN_QUERY),
    ):
        if candidate and sign_matches(candidate):
            return True
    return False
