"""手动运行的真实语音联调；会调用云端计费，使用虚构资料与临时档案。"""
import argparse
import base64
import json
import queue
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from models import CreateVoiceSessionRequest, PracticeRequest, ProgressRequest
from service.practice import create_practice
from service.progress import control_progress, read_progress
from service.session import STATE
from service.session_creation import create_voice_session
from storage.archive import SessionArchive


QUESTIONS = [
    {"id": "serial", "question": "你如何用中断接收串口数据？"},
    {"id": "buffer", "question": "环形缓冲区满了，你会如何处理？"},
    {"id": "testing", "question": "你会如何验证串口驱动的可靠性？"},
]


def safe_error(value):
    """诊断只保留必要错误，并清除所有已配置的服务密钥。"""
    text = str(value)
    for secret in (config.env_api_key(), config.openai_env()[0], config.jev_api_key()):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text[:1500]


def wait_audio(session, label, output_dir, timeout=18):
    """消费项目实际事件队列，收齐一轮音频后保存可独立解码的 Ogg 样本。"""
    started = time.monotonic()
    deadline = started + timeout
    chunks, events, texts = [], [], []
    first_audio = None
    while time.monotonic() < deadline:
        try:
            message = session.events.get(timeout=min(0.5, max(0.01, deadline - time.monotonic())))
        except queue.Empty:
            if session.closed.is_set():
                raise RuntimeError("会话提前结束，尚未收齐音频")
            continue
        if message["type"] == "local.error":
            raise RuntimeError(safe_error(message.get("message")))
        if message["type"] != "upstream.event":
            continue
        event = message["event"]
        kind = event.get("type", "")
        events.append(kind)
        if kind == "error":
            raise RuntimeError(safe_error(json.dumps(event, ensure_ascii=False)))
        if kind == "response.output_text.done":
            texts.append(event.get("text", ""))
        if kind == "response.output_audio.delta":
            data = event.get("audio") or event.get("delta") or ""
            chunks.append(base64.b64decode(data, validate=True))
            if first_audio is None:
                first_audio = time.monotonic() - started
        if kind == "response.output_audio.done":
            audio = b"".join(chunks)
            if not audio.startswith(b"OggS") or b"OpusHead" not in audio:
                raise AssertionError("收到的音频缺少 Ogg/Opus 标头")
            name = label + ".ogg"
            (output_dir / name).write_bytes(audio)
            return {"label": label, "file": name, "bytes": len(audio), "chunks": len(chunks),
                    "first_audio_seconds": round(first_audio, 3), "seconds": round(time.monotonic()-started, 3),
                    "events": list(dict.fromkeys(events)), "texts": texts}
    raise TimeoutError("等待音频结束超时；已收到事件：" + str(list(dict.fromkeys(events))))


def close_session(session):
    """等待接收线程退出后再清理临时档案；失败时主动释放测试连接。"""
    session.close("client")
    session.thread.join(5)
    if session.thread.is_alive() and session.client and session.client.transport.sock:
        try:
            session.client.transport.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        session.client.close()
        session.thread.join(2)
    STATE.release(session.id, session)
    if session.thread.is_alive():
        raise RuntimeError("测试接收线程未退出")


def run_probe(output_dir, single=False):
    """验证真实服务的开场、下一题、跳过、选题、幂等控制和结束清理。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    result = {"ok": False, "scope": "single_question" if single else "full", "model": config.UPSTREAM_MODEL,
              "voice": config.DEFAULT_VOICE, "audio": [], "controls": []}
    session = None
    with tempfile.TemporaryDirectory() as temporary, patch("storage.archive.ARCHIVE_ROOT", Path(temporary)):
        try:
            request = CreateVoiceSessionRequest(
                title="虚构语音联调样本", topic="嵌入式开发", resume="学习过串口中断与缓冲区。",
                questions=[{**item, "category": "technical", "focus": "串口驱动", "expected_points": []} for item in QUESTIONS],
                opening="语音联调开始。", closing="本次联调结束，再见。")
            if single:
                source = SessionArchive.create(metadata={"status": "completed"})
                source.write_text("job_description.txt", request.topic)
                source.write_text("resume.txt", request.resume)
                source.write_json("session_config.json", {"title": request.title,
                    "questions": [q.model_dump() for q in request.questions], "plan_version": 1})
                practice = create_practice(PracticeRequest(source_session_id=source.id, question_id="buffer"))
                request = CreateVoiceSessionRequest(archive_id=practice["metadata"]["session_id"],
                    material_version=1, plan_version=1)
            response = create_voice_session(request)
            session = STATE.get(response.session_id)
            if not session.session_confirmed.wait(15):
                raise TimeoutError("未收到 session.created；" + safe_error(session.archive.read_json("metadata.json", {}).get("last_error", "")))
            # 无人工麦克风输入的测试通过正式静音事件保活，不伪造候选人语音。
            session.set_muted(True)
            result["audio"].append(wait_audio(session, "00-opening", output_dir))
            result["connection_confirmed"] = True
            result["logid"] = session.client.response_header("X-Tt-Logid")
            operations = [("01-finish", "next", "", "")] if single else [
                ("01-next", "next", "", "serial"),
                ("02-skip", "skip", "serial", "buffer"),
                ("03-select", "select", "testing", "testing"),
                ("04-candidate", "next", "", ""),
            ]
            for label, action, question_id, expected_id in operations:
                progress = read_progress(session.id)
                request = ProgressRequest(session_id=session.id, action=action,
                    expected_revision=progress["revision"], question_id=question_id)
                started = time.monotonic()
                updated = control_progress(request)
                if not updated["ok"]:
                    raise AssertionError(updated["error"])
                progress = updated["progress"]
                if progress["current_question_id"] != expected_id:
                    raise AssertionError("切题后当前题目不符")
                audio = wait_audio(session, label, output_dir)
                if "session.updated" not in audio["events"]:
                    raise AssertionError("音频前未收到 session.updated 确认")
                result["audio"].append(audio)
                result["controls"].append({"action": action, "target": expected_id, "revision": progress["revision"],
                    "phase": progress["phase"], "seconds": round(time.monotonic()-started, 3)})
                before = session.archive.read_file("transcript.json")
                repeated = control_progress(request)
                if repeated["progress"]["revision"] != progress["revision"] or session.archive.read_file("transcript.json") != before:
                    raise AssertionError("重复修订号请求产生额外控制或转写")
            progress = read_progress(session.id)
            if single:
                result["single_finished_without_candidate_questions"] = progress["phase"] == "finished"
                if not result["single_finished_without_candidate_questions"]:
                    raise AssertionError("单题练习进入了非预期阶段")
            else:
                result["skipped_preserved"] = progress["questions"][0]["status"] == "skipped"
                if not result["skipped_preserved"]:
                    raise AssertionError("跳过记录丢失")
            transcript = session.transcript_snapshot()
            result["assistant_transcript"] = [entry["text"] for entry in transcript if entry["role"] == "assistant"]
            result["control_did_not_create_user_turns"] = not any(entry["role"] == "user" for entry in transcript)
            result["duplicate_requests_deduplicated"] = True
            if not result["control_did_not_create_user_turns"]:
                raise AssertionError("流程记录或转写角色校验失败")
            result["ok"] = True
        except Exception as exc:
            result["error_type"] = type(exc).__name__
            result["error"] = safe_error(exc)
        finally:
            if session:
                try:
                    close_session(session)
                    result["receiver_released"] = True
                    result["final_metadata"] = {k: session.archive.read_json("metadata.json", {}).get(k)
                        for k in ("status", "close_reason", "connection_stage", "turn_count")}
                except Exception as exc:
                    result.update(ok=False, close_error=safe_error(exc))
    (output_dir / "voice-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="保存虚构播报音频及脱敏测试结果的目录")
    parser.add_argument("--single", action="store_true", help="通过真实重练服务验证单题专项开场与结束分支")
    args = parser.parse_args()
    result = run_probe(args.output.resolve(), single=args.single)
    print(json.dumps(result, ensure_ascii=True), flush=True)
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
