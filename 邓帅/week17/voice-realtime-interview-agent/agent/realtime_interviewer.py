"""管理单场实时语音会话、上游连接、前端事件队列与完整转写。"""
import queue
import threading
import time
from typing import Protocol

from agent.realtime_interviewer_prompt import DEFAULT_INSTRUCTIONS
from api.doubao import DoubaoSeeduplexClient, WebSocketError
from config import (
    AUDIO_IDLE_SECONDS,
    LIVE_SCORE_INTERVAL_SECONDS,
    MAX_CALL_GRACE_SECONDS,
    MAX_CALL_SECONDS,
)
from models import (
    DuplexSessionConfig,
    InterviewTranscriptEntry,
    LiveScoreRecord,
    SessionEvent,
)
from utils.time import now_iso


class TranscriptArchive(Protocol):
    """Minimal persistence contract required by one live interviewer session."""

    id: str

    def update_metadata(self, **updates): ...

    def write_transcript(self, transcript): ...

    def append_jsonl(self, name, value, model_type=None): ...


class RealtimeInterviewerAgent:
    """将浏览器音频接入上游 Seeduplex，并在后台线程持续处理双向事件。"""

    def __init__(self, config, *, archive: TranscriptArchive, on_finished=None, live_scorer=None):
        self.config = DuplexSessionConfig.model_validate(config)
        self.id = str(self.config.archive_id or archive.id)
        self.archive = archive
        self.events = queue.Queue()
        self.transcript: list[InterviewTranscriptEntry] = []
        self.transcript_lock = threading.RLock()
        self.client = None
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.started_at = time.time()
        self.last_audio_at = self.started_at
        self.muted = False
        self.close_reason = ""
        self.usage = {}
        self._on_finished = on_finished
        self._transcription_start = {}
        self._response_start = None
        # 实时评分由独立线程驱动；锁保证同一时刻只有一次 JEV 调用。
        self.live_scorer = live_scorer
        self._live_score_lock = threading.Lock()
        self._live_score_user_turns = 0
        self._live_score_thread = None
        self.archive.update_metadata(
            status="active",
            started_at=now_iso(),
            title=self.config.title,
            question_count=len(self.config.questions),
        )
        self.archive.write_transcript(self.transcript)

    def start(self):
        """在会话已登记到 SessionState 后启动上游接收和超时监控线程。"""
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        threading.Thread(target=self._watch, daemon=True).start()
        self._start_live_score_loop()

    def emit(self, event_type, payload):
        """把上游或本地状态事件放入队列，由 SSE 请求线程转发给浏览器。"""
        event = SessionEvent(type=event_type, ts=time.time(), **payload)
        self.events.put(event.model_dump(mode="json", exclude_unset=True))

    def _record_transcript(self, role, text, timestamp=None):
        """追加一条有效转写，并在锁内同步更新归档，保证评估读取完整快照。"""
        text = str(text or "").strip()
        if not text:
            return
        entry = InterviewTranscriptEntry(role=role, text=text, ts=timestamp or now_iso())
        with self.transcript_lock:
            self.transcript.append(entry)
            self.archive.write_transcript(list(self.transcript))

    def transcript_snapshot(self):
        """在锁内复制转写列表，避免评估期间与后台接收线程发生竞争。"""
        with self.transcript_lock:
            return [item.model_dump(mode="json", exclude_unset=True) for item in self.transcript]

    def _run(self):
        """建立上游 WebSocket 会话，并将转写、用量和连接状态事件归档。"""
        try:
            self.client = DoubaoSeeduplexClient(api_key=self.config.api_key, connect_id=self.id)
            self.client.connect()
            self.emit("local.connected", {"session_id": self.id, "logid": self.client.response_header("X-Tt-Logid")})
            session_create = self.client.session_create_event(
                self.config,
                instructions=self.config.instructions or DEFAULT_INSTRUCTIONS,
            )
            self.emit("local.outgoing", {"event": session_create})
            self.client.send_event(session_create)
            self.started_at = self.last_audio_at = time.time()
            self.ready.set()
            # 由单一接收线程按上游顺序处理事件；HTTP 线程只负责发送控制/音频帧。
            while not self.closed.is_set():
                msg = self.client.receive_event()
                recv_at = time.time()
                self.emit("upstream.event", {"event": msg})
                mtype = msg.get("type")
                if mtype == "session.created":
                    opening = self.config.opening.strip()
                    if opening:
                        self.speak(opening)
                if mtype == "conversation.item.input_audio_transcription.started":
                    item_id = msg.get("item_id") or ""
                    self._transcription_start[item_id] = recv_at
                if mtype == "conversation.item.input_audio_transcription.completed":
                    text = str(msg.get("text") or msg.get("transcript") or "").strip()
                    item_id = msg.get("item_id") or ""
                    t0 = self._transcription_start.pop(item_id, None)
                    elapsed = f"{recv_at - t0:.2f}s" if t0 else "?"
                    print(f"[session {self.id[:8]}] transcription item={item_id} elapsed={elapsed} text={text!r}", flush=True)
                    if text:
                        self._record_transcript("user", text, now_iso())
                if mtype == "response.output_audio.started":
                    self._response_start = recv_at
                if mtype == "response.output_audio.done":
                    t0 = self._response_start
                    elapsed = f"{recv_at - t0:.2f}s" if t0 else "?"
                    print(f"[session {self.id[:8]}] response.audio.done elapsed={elapsed}", flush=True)
                    self._response_start = None
                # 只在文本片段完成时记入面试官转写，避免将流式增量重复保存；音频块仍只推给浏览器播放。
                if mtype == "response.output_text.done":
                    text = str(msg.get("text") or (msg.get("delta") or {}).get("text") or "").strip()
                    if text:
                        self._record_transcript("assistant", text, now_iso())
                if mtype == "response.done":
                    self._add_usage(msg.get("usage") or {})
                if mtype in ("session.closed", "error"):
                    if mtype == "error":
                        self.close_reason = self.close_reason or "upstream_error"
                        self.archive.update_metadata(status="failed", last_error=str(msg.get("message") or msg))
                    break
        except Exception as exc:
            if not self.closed.is_set():
                self.close_reason = self.close_reason or "upstream_error"
                self.archive.update_metadata(status="failed", last_error=str(exc))
                self.emit("local.error", {"message": str(exc)})
        finally:
            self.closed.set()
            self.ready.set()
            if self.client:
                self.client.close()
            duration = round(time.time() - self.started_at, 1)
            reason = self.close_reason or "upstream"
            self.archive.update_metadata(
                status="failed" if reason == "upstream_error" else "completed",
                ended_at=now_iso(),
                close_reason=reason,
                duration_seconds=duration,
                usage=self.usage,
                turn_count=len(self.transcript_snapshot()),
            )
            print(f"[session {self.id}] closed reason={reason} duration={duration}s usage={self.usage}", flush=True)
            # 先移出活动集合并放入短暂的终态事件缓存，再通知 SSE 消费者。
            if self._on_finished:
                self._on_finished(self)
            self.emit("local.closed", {"reason": reason, "duration": duration, "usage": self.usage})

    def _add_usage(self, usage, prefix=""):
        # 上游用量对象可能嵌套多层；压平成点分路径后累加，便于多轮响应统一归档。
        for key, value in usage.items():
            name = prefix + key
            if isinstance(value, dict):
                self._add_usage(value, name + ".")
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                self.usage[name] = self.usage.get(name, 0) + value

    def _watch(self):
        """服务端超时兜底：客户端失联、长时间无音频或通话超时均主动结束。"""
        self.ready.wait()
        while not self.closed.wait(1):
            now = time.time()
            if now - self.started_at > MAX_CALL_SECONDS + MAX_CALL_GRACE_SECONDS:
                reason = "max_duration"
            elif not self.muted and now - self.last_audio_at > AUDIO_IDLE_SECONDS:
                reason = "audio_idle"
            else:
                continue
            self.emit("local.warning", {"message": f"服务端强制结束会话：{reason}"})
            self.close(reason)
            return

    def _wait_ready(self):
        self.ready.wait(timeout=30)

    def run_live_score_tick(self, now=None):
        """对当前累计转写做一次实时评分；无新增候选人发言、上一次未返回或未配置时跳过。"""
        scorer = self.live_scorer
        if not scorer or self.closed.is_set() or scorer.disabled_reason:
            return None
        snapshot = self.transcript_snapshot()
        user_turns = sum(1 for item in snapshot if item.get("role") == "user")
        if not user_turns or user_turns == self._live_score_user_turns:
            return None
        if not self._live_score_lock.acquire(blocking=False):
            return None
        try:
            elapsed = int((now or time.time()) - self.started_at)
            record = scorer.score(transcript=snapshot, elapsed_seconds=elapsed)
        finally:
            self._live_score_lock.release()
        # 评分失败时保留上次成功计数，下一分钟有新发言或 JEV 恢复后可重试。
        if record.available:
            self._live_score_user_turns = user_turns
        self._publish_live_score(record)
        return record

    def _publish_live_score(self, record: LiveScoreRecord):
        self.emit("local.score", record.model_dump(mode="json", exclude_unset=True))
        self.archive.append_jsonl("live_scores.jsonl", record, LiveScoreRecord)

    def _start_live_score_loop(self):
        """启动实时评分线程；配置缺失时只推送一次原因，不反复请求。"""
        if not self.live_scorer or (self._live_score_thread and self._live_score_thread.is_alive()):
            return
        self._live_score_thread = threading.Thread(target=self._live_score_loop, daemon=True)
        self._live_score_thread.start()

    def _live_score_loop(self):
        self.ready.wait()
        while not self.closed.is_set():
            if self.live_scorer.disabled_reason:
                self._publish_live_score(LiveScoreRecord(
                    recorded_at=now_iso(),
                    available=False,
                    error=self.live_scorer.disabled_reason,
                ))
                return
            if self.closed.wait(LIVE_SCORE_INTERVAL_SECONDS):
                return
            try:
                self.run_live_score_tick()
            except Exception as exc:  # 评分线程的异常不能拖垮正在进行的面试会话
                self._publish_live_score(LiveScoreRecord(
                    recorded_at=now_iso(),
                    available=False,
                    error=f"实时评分异常：{exc}",
                ))

    def send_audio(self, audio_b64):
        """向上游追加一帧 Base64 PCM 音频，并刷新最近音频时间。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.append_audio(audio_b64)
        self.last_audio_at = time.time()

    def send_audio_bytes(self, audio):
        """向上游追加一帧二进制 PCM 音频，并刷新最近音频时间。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.append_audio_bytes(audio)
        self.last_audio_at = time.time()

    def set_muted(self, muted):
        """切换上行静音状态，停止发送音频帧并通知上游，不持续上传静音帧。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.set_muted(muted)
        self.muted = muted
        # 静音期间不会上传音频；切换状态时刷新计时，避免解除静音后立刻触发空闲超时。
        self.last_audio_at = time.time()

    def speak(self, text):
        """直接请求上游 TTS 播报固定文本，不触发模型生成回答。"""
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.speak(text)
        self._record_transcript("assistant", text)

    def commit_audio(self):
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.commit_audio()

    def send_text(self, text):
        self._wait_ready()
        if not self.client:
            raise WebSocketError("session not connected")
        self.client.send_text(text)

    def close(self, reason="client"):
        if self.closed.is_set():
            return
        self.close_reason = self.close_reason or reason
        self._wait_ready()
        if self.client:
            try:
                self.client.close_session()
            except (WebSocketError, OSError):
                pass
        self.closed.set()


