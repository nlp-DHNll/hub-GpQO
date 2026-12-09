# CLAUDE.md

This file provides guidance for coding agents working in this repository. Treat product/design documents as reference material; follow the current user request when it changes the product direction.

## Repository purpose

This project is a Chinese voice mock-interview assistant. A candidate supplies a job description and résumé, receives a tailored interview plan with private answer points, completes a spoken interview with the Doubao Seeduplex realtime model, and gets one evidence-based report after the call.

The product uses three model roles at separate stages:

- OpenAI Agents SDK (or a compatible configured model) is used during preparation to generate interview questions and private answer points.
- Doubao Seeduplex conducts the live voice conversation.
- Alibaba Cloud JEV `decision-model` runs after the interview: it classifies each generated question as answered / partial / unanswered / not asked / insufficient evidence, then scores five dimensions and each answer with five-level criteria. Each dimension has its own criteria, and each question's criteria include that question's focus and expected points. JEV's `score` is the probability-weighted expected criterion index (0–4), normalized to 0–100. The report computes its overall score as an equal-weighted average of the five dimension scores; JEV's independent overall assessment is retained only as a cross-check. No text-generation model is called after the interview. JEV does not generate prose; the final report contains its structured statuses and scores.

Use the configured JEV endpoint/model and API keys from process environment variables or the root `.env`. Never print, commit, or expose API keys. The candidate résumé and job description are not persisted in browser local storage.

The older `docs/语音Agent产品设计.md` and `docs/语音Agent调研.md` describe the prior interview/research product and remain background references; they are not the current product specification.

## Code layout

- `main_server.py` — starts the FastAPI/ASGI application.
- `router/app.py` — FastAPI app assembly, middleware, exception handling, and static mounting. `router/access.py` holds the access-sign helpers shared by the HTTP middleware and the audio WebSocket. `router/interview.py`, `router/session.py`, and `router/history.py` define inbound routes by product area.
- `service/` — application workflows for preparation, document parsing, session lifecycle, evaluation, and post-interview advice. `service/session_registry.py` owns the live-session registry, `service/advice.py` orchestrates idempotent advice generation, and `service/reporting/` renders `report.json` and `summary.md`.
- `agent/` — business-role modules grouped by interview stage: `preparation.py` exposes `InterviewQuestionAgent.generate_plan()`, `realtime/` holds the live `RealtimeInterviewerAgent` and its prompt builder, `post_interview/` holds `PostInterviewEvaluator.evaluate()`, the stateless status and scoring stages, and `PostInterviewAdvisor` with its prompt builder, and `live_scoring.py` scores recent transcript windows periodically during the call.
- `providers/` — outbound model clients. `llm.py` runs structured Agents SDK tasks; `jev.py` handles JEV HTTP requests and response validation; `doubao.py` drives the Seeduplex WebSocket transport.
- `storage/archive.py` — per-interview local archive under `DATA_DIR/<session-id>/`; validates IDs and filenames and writes metadata, text, JSON, and JSONL records. Archive filenames live in `storage/names.py`; use those constants instead of literals. `storage/history.py` indexes archives for the history browser and caches results by `(directory name, metadata mtime)` until an archive changes.
- `service/documents.py` — dispatches TXT/Markdown, DOCX, and optional `pypdf` parsing.
- `devtools/fakes.py` — deterministic `FakeLLM`/`FakeJEV` stubs shared by `scripts/mock_e2e.py` and tests; failures can be injected by call index.
- `skills/voice-interview/` — operational skill for archive review: `SKILL.md`, scripts to validate archives, print reports, and regenerate advice offline, plus reference docs for archive format, scoring rubric, and coaching methodology. Scripts assume the repository root and must not modify transcripts or reports.
- `utils/time.py` — shared UTC timestamp formatting.
- `models/` — project-wide Pydantic models, split into interview, session, protocol, live, HTTP, archive/report, and JEV modules. Import shared models from `models` and define cross-package data structures in the relevant submodule.
- `agent/realtime/prompt.py` — builds the live mock-interviewer prompt and silence nudges. Do not include `expected_points` in the live prompt; those are private coaching/evaluation hints.
- `static/index.html`, `static/style.css`, `static/js/` — preparation, live call, history, and evaluation UI; JavaScript is split into audio utilities, call state, history, report rendering, and page orchestration.
- `docs/web_duplex_demo/` — vendor demo for protocol reference. Read `docs/豆包实时语音模型API.md` before changing upstream event handling.

The request flow is `router → service → agent`; services also use `storage/` for persistence, and the realtime interviewer uses `providers/doubao.py` for Seeduplex transport. Role agents own interview behavior and evaluation policy; `providers/` owns reusable model clients. Keep JEV request transport separate from post-interview status and scoring policy.

## Configuration

The root `.env` contains credentials and non-secret runtime settings. Keep it out of version control and do not print its contents. `.env.example` lists the supported names.

- `DOUBAO_API_KEY` — Seeduplex speech session.
- `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` — interview-plan generation only.
- `DASHSCOPE_API_KEY` — Alibaba Cloud JEV scores.
- `JEV_URL`, `JEV_MODEL` — JEV endpoint and model.
- `UPSTREAM_HOST`, `UPSTREAM_PATH`, `UPSTREAM_MODEL`, `DEFAULT_VOICE` — Seeduplex endpoint/model/voice.
- `ACCESS_SIGN` — optional access gate. When set, every `/api` path (both prefixes) and the audio WebSocket require the sign via the `_sign` cookie, `X-Access-Sign` header, or `?sign=`; a page opened with `?sign=` receives the cookie. Empty values disable the gate and log a startup warning.
- `LIVE_SCORE_MAX_TURNS` — number of most recent transcript turns sent for each live process score; defaults to 30.
- `DATA_DIR` — local per-interview archive root; defaults to `./data`.

`config.py` reads process environment variables first, then `.env`. Host, path, model, voice, and JEV endpoint settings are configured there; do not hard-code these values in application code.

Install Python dependencies with `python3 -m pip install -r requirements.txt` (or `python3 -m pip install -e ".[dev]"`). DOCX and text-file extraction use the standard library; `pypdf` enables PDF text extraction.

## Run

```bash
python3 main_server.py --host 127.0.0.1 --port 8790
```

Open `http://127.0.0.1:8790`. There is no linter configuration; `tests/` holds 96 network-free tests (`python3 -m pytest -q`), including full-ASGI integration tests for access control, request limits, error redaction, live-score windows, archive locking, and history caching. `scripts/` holds archive inspection utilities, and `devtools/fakes.py` holds stubs shared with the tests.

## Main API flow

- `POST /api/document` — parse an uploaded résumé TXT/MD/DOCX/PDF file to text.
- `POST /api/prepare` — use job description text or up to four job screenshots, résumé text/document or up to four résumé images, technical/non-technical question counts, and difficulty to generate the interview plan. Image uploads are capped at 8 MB each and 10 MB total per group.
- `POST /api/session` — create a voice session. Questions include category, focus, and private answer points; the live interviewer receives the category, question, and focus but not answer points.
- `WebSocket /api/audio/ws?session_id=...` — persistent browser audio uplink. Send 640-byte binary PCM frames and JSON `flush`, `audio_commit`, or `mute` control messages.
- `POST /api/audio`, `/api/audio_commit`, `/api/mute` — compatibility endpoints for older clients; the browser uses the WebSocket uplink.
- `POST /api/prompt`, `/api/close` — voice session controls.
- `POST /api/extract` — run and cache the final JEV status-and-score stage from the complete transcript.
- `GET /api/events?session_id=...` — upstream SSE stream.
- `GET /api/history` and `GET /api/history/<session-id>` — browse locally archived interviews and their details. `GET /api/history/<session-id>/file?name=...` downloads an archived source or result file.

When `ACCESS_SIGN` is configured, every API route above and the audio WebSocket require the sign; missing or invalid credentials return 403, and the WebSocket closes with 4401 before accepting the handshake.

## Important implementation details

- The browser resamples microphone input to 16 kHz mono PCM and sends uniform 20 ms binary frames (640 bytes) over the persistent `/api/audio/ws` WebSocket. Audio commit and mute controls use the same connection to preserve frame ordering. Preserve this cadence unless muted.
- Every interview gets a folder at `DATA_DIR/<session-id>/` (default `./data/<session-id>/`). Keep the résumé/job text and uploaded source files, preparation request, generated `plan.json`, session configuration, timestamped `transcript.json`/`transcript.txt`, and final `report.json` together. The default `data/` directory is ignored by Git because it contains personal interview data.
- `RealtimeInterviewerAgent.transcript` is the in-memory working copy and `transcript.json`/`transcript.txt` are the durable transcript. Keep final JEV evaluation idempotent and save its structured report in the same interview archive.
- Live process scoring is background-only: when `LIVE_SCORE_ENABLED` is on and `DASHSCOPE_API_KEY` exists, a ticker scores the most recent `LIVE_SCORE_MAX_TURNS` turns (five dimensions plus overall) every `LIVE_SCORE_INTERVAL_SECONDS` and appends one record to `live_scores.jsonl`. Skip ticks without new transcript, store JEV failures inside the record without interrupting the call, never emit an SSE event, and never add scores to the live interviewer prompt. The final report attaches valid records as `live_trend`; process scores must not change `overall_score` or any final dimension score.
- Post-interview advice is generated asynchronously after the report is written: `service/advice.py` caches `advice.json`, guards concurrent generation per session, and records `advice_status`/`advice_error` in metadata. `GET /api/advice/{session_id}` starts a background job when missing and returns `pending`; the prompt may use `expected_points` but must not re-score, change answer statuses, or invent resume facts (resume images are not readable text).
- The application stores recognized dialogue text and related documents/results; it does not record raw microphone audio.
- JEV status judgments use `choice` over the complete transcript. The next JEV phase uses `score` with five ordered criteria levels; its expected score can be fractional and is normalized from 0–4 to 0–100. If JEV is unavailable, leave statuses and scores unavailable; do not call a language model as a fallback.
- The JEV API supports at most 16 typed questions per request. The UI allows up to 20 interview questions; status judgment takes up to two calls, followed by up to two score calls for the overall result, five dimensions, and every question. Keep JEV failures visible and show scores/statuses as unavailable rather than substituting language-model judgments.
- The interview should assess only job-related evidence. Do not infer or score protected or sensitive personal traits. Do not present a practice score as a hiring decision.
- Silence timing depends on browser audio playback completion (`output_audio.done` arrives before playback ends). Keep automatic call close behavior aligned with the existing playback watcher.
- `agent/` must not be renamed to `agents/`; that name conflicts with the OpenAI Agents SDK package.
- Access control lives in `router/access.py`. Only `/api` paths are gated (static pages/assets stay public so `?sign=` can bootstrap the cookie); compare signs with `hmac.compare_digest`; the WebSocket must be checked before `accept()` and closed with code 4401.
- POST requests must declare a valid `Content-Length`: missing → 411, malformed → 400, larger than 32 MB → 413. Reject before reading the body.
- Unhandled exceptions return a generic 500 plus `request_id`; log the traceback server-side. JEV HTTP error bodies are logged, never returned to the browser.
- `evaluate_interview` must never hold `archive.exclusive()` across a JEV network call: read and validate under the lock, call JEV outside it, then re-acquire and double-check before writing so a concurrent request reuses the cached report.
- Use `FlexibleModel.api_dump()` at HTTP boundaries so model defaults (for example `advice.available=True`) survive serialization; keep `exclude_unset=True` for persistence.
- History listing is cached by `(archive directory, metadata mtime)`; invalidate when archives are added or metadata is rewritten.
