"""使用临时档案和模拟供应商验证第一阶段，绝不调用云端或改写真实数据。"""
import base64
import hashlib
import re
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from models import JEVResponse
from router.app import create_app
from storage.archive import SessionArchive


PLAN = {
    "role_title": "嵌入式开发", "role_summary": "开发设备", "evaluation_criteria": ["专业能力"],
    "questions": [{"question": "如何实现串口通信？", "category": "technical", "focus": "串口",
                   "expected_points": ["中断", "缓冲区"]}],
}
ENV = {
    "OPENAI_API_KEY": "test-secret", "OPENAI_MODEL": "text-test",
    "DOUBAO_API_KEY": "voice-secret", "UPSTREAM_HOST": "voice.example", "UPSTREAM_PATH": "/voice",
    "UPSTREAM_MODEL": "voice-test", "DEFAULT_VOICE": "test-voice",
    "DASHSCOPE_API_KEY": "jev-secret", "JEV_URL": "https://jev.example", "JEV_MODEL": "decision-test",
    "VISION_MODEL": "vision-test", "VISION_API_KEY": "vision-secret",
}


class StageOneTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for target, value in [("storage.archive.ARCHIVE_ROOT", Path(self.temp.name)), ("config.ENV", ENV)]:
            mocker = patch(target, value)
            mocker.start()
            self.addCleanup(mocker.stop)
        self.client = TestClient(create_app())
        self.addCleanup(self.client.close)
        self.inputs = []

    def model_reply(self, **kwargs):
        self.inputs.append(kwargs)
        output = {"text": "候选人负责 STM32 串口中断项目"} if kwargs["name"] == "Material Extraction" else PLAN
        return kwargs["output_type"].model_validate(output)

    def upload(self, images=False):
        payload = {"job_description": "招聘 STM32 工程师", "resume": "候选人负责串口中断项目",
                   "technical_question_count": 1, "nontechnical_question_count": 0}
        if images:
            payload["resume"] = ""
            payload["resume_images"] = [{"filename": "resume.png", "mime_type": "image/png",
                                         "content_base64": base64.b64encode(b"image-fixture").decode()}]
        return self.client.post("/api/materials", json=payload)

    def confirmed_materials(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        snapshot = data["materials"]
        response = self.client.post("/api/materials/confirm", json={
            "preparation_id": data["preparation_id"], "material_version": snapshot["version"],
            "job_description": snapshot["job_description"], "resume": snapshot["resume"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_preflight_reports_presence_without_secret_values(self):
        response = self.client.get("/api/preflight?requires_vision=true")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ready"])
        for value in ENV.values():
            self.assertNotIn(value, response.text)

    def test_preflight_scripts_use_current_content_versions(self):
        """脚本内容变化必须换缓存地址，防止新页面仍执行旧版设备检测。"""
        page = self.client.get("/voice-interview/")
        self.assertEqual(page.status_code, 200)
        sources = re.findall(r'<script src="([^"]+)"', page.text)
        for name in ("preflight", "app"):
            source = next(item for item in sources if item.startswith(f"js/{name}.js"))
            script = self.client.get(f"/voice-interview/{source}")
            self.assertEqual(script.status_code, 200)
            version = hashlib.sha256(script.content).hexdigest()[:12]
            self.assertEqual(source, f"js/{name}.js?v={version}")

    def test_text_preflight_does_not_require_vision(self):
        with patch("config.ENV", {k: v for k, v in ENV.items() if not k.startswith("VISION_")}):
            self.assertTrue(self.client.get("/api/preflight").json()["ready"])
            data = self.client.get("/api/preflight?requires_vision=true").json()
            self.assertFalse(data["ready"])
            self.assertIn("VISION_MODEL", data["missing"])

    def test_blank_vision_credentials_reuse_text_credentials(self):
        with patch("config.ENV", {**ENV, "VISION_API_KEY": "", "VISION_BASE_URL": ""}):
            response = self.client.get("/api/preflight?requires_vision=true")
        self.assertTrue(response.json()["ready"], response.text)

    def test_image_text_reaches_plan_voice_and_archive(self):
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.model_reply):
            response = self.upload(images=True)
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertIn("STM32", data["materials"]["resume"])
            sid = data["preparation_id"]
            confirmed = self.client.post("/api/materials/confirm", json={
                "preparation_id": sid, "material_version": 1,
                "job_description": "招聘 STM32 工程师", "resume": "已核对：STM32 串口 DMA 项目",
            }).json()
            version = confirmed["materials"]["version"]
            prepared = self.client.post("/api/prepare", json={
                "preparation_id": sid, "material_version": version,
                "technical_question_count": 1, "nontechnical_question_count": 0,
            })
            self.assertEqual(prepared.status_code, 200, prepared.text)
            self.assertTrue(prepared.json()["ok"])
            self.assertIn("已核对：STM32 串口 DMA 项目", self.inputs[-1]["instructions"])
            final_plan = self.client.post("/api/plan/confirm", json={"preparation_id": sid,
                "material_version": version, "plan_version": prepared.json()["plan"]["version"]}).json()["plan"]
            captured = []
            def start(config):
                captured.append(config)
                return SimpleNamespace(id=config.archive_id)
            with patch("service.session_creation.STATE.create", side_effect=start):
                created = self.client.post("/api/session", json={
                    "archive_id": sid, "material_version": version, "plan_version": final_plan["version"], "resume": "浏览器过期文字",
                })
            self.assertEqual(created.status_code, 200, created.text)
            self.assertEqual(captured[0].resume, "已核对：STM32 串口 DMA 项目")
            self.assertIn("已核对：STM32 串口 DMA 项目", captured[0].instructions)
            archive = SessionArchive(created.json()["session_id"])
            self.assertEqual(archive.read_text("resume.txt"), "已核对：STM32 串口 DMA 项目")
            self.assertTrue((archive.path / "resume_image_01.png").exists())

    def test_extraction_failure_keeps_original_and_can_retry(self):
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=TimeoutError("timeout")):
            response = self.upload(images=True)
        self.assertEqual(response.status_code, 200, response.text)
        failed = response.json()
        self.assertFalse(failed["ok"])
        archive = SessionArchive(failed["preparation_id"])
        self.assertTrue((archive.path / "resume_image_01.png").exists())
        self.assertNotEqual(archive.read_json("metadata.json")["status"], "prepared")
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.model_reply):
            retry = self.client.post("/api/materials", json={
                "preparation_id": archive.id, "material_version": failed["materials"]["version"],
                "technical_question_count": 1, "nontechnical_question_count": 0,
            })
        self.assertTrue(retry.json()["ok"], retry.text)
        self.assertIn("STM32", retry.json()["materials"]["resume"])

    def test_correction_invalidates_old_plan_version(self):
        data = self.confirmed_materials()
        sid, version = data["preparation_id"], data["materials"]["version"]
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.model_reply):
            self.client.post("/api/prepare", json={"preparation_id": sid, "material_version": version,
                                                   "technical_question_count": 1, "nontechnical_question_count": 0})
        updated = self.client.post("/api/materials/confirm", json={
            "preparation_id": sid, "material_version": version,
            "job_description": "招聘 DMA 工程师", "resume": "新的项目经历",
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        rejected = self.client.post("/api/session", json={"archive_id": sid, "material_version": version})
        self.assertEqual(rejected.status_code, 400)

    def make_finished(self):
        archive = SessionArchive.create(metadata={"status": "completed"})
        archive.write_text("job_description.txt", "STM32 工程师")
        archive.write_text("resume.txt", "完整简历文字")
        archive.write_json("session_config.json", {"questions": PLAN["questions"], "evaluation_criteria": "专业能力"})
        archive.write_transcript([{"role": "assistant", "text": "如何实现串口通信？"},
                                  {"role": "user", "text": "用中断接收并写入缓冲区"}])
        return archive

    def provider(self, *, state, questions, api_key):
        stage = "status" if next(iter(questions.values())).type == "choice" else "score"
        self.calls.append(stage)
        self.assertEqual(state.candidate_resume if hasattr(state, "candidate_resume") else state["candidate_resume"], "完整简历文字")
        if stage == self.fail_stage:
            return None, "模拟超时，结果不确定"
        answers = {key: ({"type": "choice", "choice": self.answer_status, "confidence": 0.9}
                         if stage == "status" else {"type": "score", "score": 3, "confidence": 0.9})
                   for key in questions}
        return JEVResponse(answers=answers, model="decision-test"), ""

    def evaluate(self, archive, **extra):
        result = self.client.post("/api/extract", json={"session_id": archive.id, **extra})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()["answers"]

    def test_retry_failed_scores_preserves_status_and_deduplicates_revision(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "score", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            self.assertEqual(self.calls, ["status", "score"])
            self.assertEqual(first["stages"]["status"], "succeeded")
            self.evaluate(archive)
            self.assertEqual(self.calls, ["status", "score"])
            self.fail_stage = ""
            retried = self.evaluate(archive, retry_failed=True, expected_revision=first["revision"])
            self.assertEqual(retried["overall_score"], 75)
            self.assertEqual(self.calls, ["status", "score", "score"])
            self.evaluate(archive, retry_failed=True, expected_revision=first["revision"])
            self.assertEqual(len(self.calls), 3)

    def test_status_recovery_recomputes_all_scores(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "status", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            self.fail_stage = ""
            report = self.evaluate(archive, retry_failed=True, expected_revision=first["revision"])
        self.assertEqual(self.calls, ["status", "score", "status", "score"])
        self.assertEqual(report["question_results"][0]["status"], "answered")

    def test_concurrent_failed_retries_are_not_repeated(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "score", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: self.evaluate(
                    archive, retry_failed=True, expected_revision=first["revision"]), range(2)))
        self.assertEqual(self.calls, ["status", "score", "score"])
        self.assertEqual(results[0]["revision"], results[1]["revision"])

    def test_changed_input_invalidates_evaluation_cache(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            self.evaluate(archive)
            archive.write_transcript([{"role": "user", "text": "补充：DMA 配合环形缓冲"}])
            self.evaluate(archive)
        self.assertEqual(self.calls, ["status", "score", "status", "score"])

    def test_legacy_partial_report_reuses_successful_status(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "score", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            legacy = {key: value for key, value in first.items() if key not in {"revision", "stages", "input_fingerprint"}}
            archive.write_json("report.json", legacy)
            (archive.path / "evaluation_cache.json").unlink()
            self.fail_stage = ""
            report = self.evaluate(archive, retry_failed=True, expected_revision=0)
        self.assertEqual(self.calls, ["status", "score", "score"])
        self.assertEqual(report["overall_score"], 75)

    def test_interrupted_retry_can_be_refreshed_without_repeating_provider_call(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "score", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            cache = archive.read_json("evaluation_cache.json")
            cache["revision"] += 1
            cache["stages"]["score"]["status"] = "processing"
            archive.write_json("evaluation_cache.json", cache)
            refreshed = self.evaluate(archive)
        self.assertGreaterEqual(refreshed["revision"], cache["revision"])
        self.assertEqual(refreshed["stages"]["score"], "failed")
        self.assertEqual(self.calls, ["status", "score"])

    def test_retry_voice_uses_new_archive_and_preserves_previous_transcript(self):
        data = self.confirmed_materials()
        sid, version = data["preparation_id"], data["materials"]["version"]
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.model_reply):
            self.client.post("/api/prepare", json={"preparation_id": sid, "material_version": version,
                                                   "technical_question_count": 1, "nontechnical_question_count": 0})
        source = SessionArchive(sid)
        final_plan = self.client.post("/api/plan/confirm", json={"preparation_id": sid,
            "material_version": version, "plan_version": source.read_json("plan.json")["version"]}).json()["plan"]
        source.update_metadata(status="failed")
        source.write_transcript([{"role": "user", "text": "旧会话的回答"}])
        with patch("service.session_creation.STATE.create", side_effect=lambda config: SimpleNamespace(id=config.archive_id)):
            response = self.client.post("/api/session", json={"archive_id": sid, "material_version": version, "plan_version": final_plan["version"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotEqual(response.json()["session_id"], sid)
        self.assertEqual(source.read_json("transcript.json")[0]["text"], "旧会话的回答")
        target = SessionArchive(response.json()["session_id"])
        self.assertEqual(target.read_text("resume.txt"), "候选人负责串口中断项目")
        self.assertIsNone(target.read_json("transcript.json"))

    def test_history_retry_recovers_interrupted_revision_before_replaying(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "score", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            cache = archive.read_json("evaluation_cache.json")
            cache["revision"] += 1
            cache["stages"]["score"]["status"] = "processing"
            archive.write_json("evaluation_cache.json", cache)
            recovered = self.evaluate(archive, retry_failed=True, expected_revision=first["revision"])
            self.assertGreater(recovered["revision"], first["revision"])
            self.assertEqual(self.calls, ["status", "score"])
            self.fail_stage = ""
            self.assertEqual(self.evaluate(archive, retry_failed=True,
                expected_revision=recovered["revision"])["overall_score"], 75)

    def test_status_snapshot_invalidates_score_in_same_write(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "status", "answered"
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            first = self.evaluate(archive)
            self.fail_stage = ""
            original = SessionArchive.write_json

            def checked_write(target, name, value):
                if name == "evaluation_cache.json" and value["stages"].get("status", {}).get("status") == "succeeded":
                    score = value["stages"].get("score", {})
                    if len(self.calls) == 3:
                        self.assertNotEqual(score.get("status"), "succeeded", "新状态不可与旧评分同时持久化")
                return original(target, name, value)

            with patch.object(SessionArchive, "write_json", checked_write):
                self.evaluate(archive, retry_failed=True, expected_revision=first["revision"])

    def test_ancestor_retry_cannot_bypass_active_descendant(self):
        source = SessionArchive.create(metadata={"status": "failed"})
        child = SessionArchive.create(metadata={"status": "failed", "preparation_id": source.id})
        active = SessionArchive.create(metadata={"status": "active", "preparation_id": child.id})
        source.update_metadata(latest_session_id=child.id)
        child.update_metadata(latest_session_id=active.id)
        with patch("service.session_creation.STATE.get", side_effect=lambda sid: object() if sid == active.id else None), \
             patch("service.session_creation.STATE.create") as create:
            result = self.client.post("/api/session", json={"archive_id": source.id})
        self.assertEqual(result.status_code, 400)
        create.assert_not_called()

    def test_legacy_session_does_not_send_private_answer_points(self):
        captured = []
        def start(config):
            captured.append(config)
            return SimpleNamespace(id=config.archive_id)
        with patch("service.session_creation.STATE.create", side_effect=start):
            response = self.client.post("/api/session", json={"topic": "岗位", "resume": "简历",
                "questions": [{"question": "串口方案？", "category": "technical", "focus": "串口", "expected_points": ["秘密参考答案"]}]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("秘密参考答案", captured[0].instructions)

    def test_concurrent_preparation_failures_share_one_attempt(self):
        data = self.confirmed_materials()
        payload = {"preparation_id": data["preparation_id"], "material_version": data["materials"]["version"],
                   "technical_question_count": 1, "nontechnical_question_count": 0}
        with patch("agent.interview_preparation.InterviewQuestionAgent.generate_plan", side_effect=TimeoutError()) as generate:
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: self.client.post("/api/prepare", json=payload).json(), range(2)))
            self.assertEqual(generate.call_count, 1)
            self.assertEqual(results[0]["preparation_revision"], results[1]["preparation_revision"])
            self.client.post("/api/prepare", json={**payload, "preparation_revision": results[0]["preparation_revision"]})
            self.assertEqual(generate.call_count, 2)

    def test_concurrent_extraction_failures_share_one_attempt(self):
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=TimeoutError()) as extract:
            failed = self.upload(images=True).json()
            payload = {"preparation_id": failed["preparation_id"], "material_version": failed["materials"]["version"],
                       "technical_question_count": 1, "nontechnical_question_count": 0}
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda _: self.client.post("/api/materials", json=payload).json(), range(2)))
            self.assertEqual(extract.call_count, 2)
            self.assertEqual(results[0]["materials"]["version"], results[1]["materials"]["version"])

    def test_browser_transport_failures_are_recoverable_archives(self):
        from agent.realtime_interviewer import RealtimeInterviewerAgent
        from models import DuplexSessionConfig
        for reason in ("audio_uplink_error", "audio_uplink_disconnect", "sse_error", "sse_disconnect", "local_error", "control_error"):
            with self.subTest(reason=reason):
                archive = SessionArchive.create()
                agent = RealtimeInterviewerAgent(DuplexSessionConfig(api_key="test", archive_id=archive.id), archive=archive)
                agent.closed.set()
                agent.close_reason = reason
                with patch("agent.realtime_interviewer.DoubaoSeeduplexClient"):
                    agent._run()
                self.assertEqual(archive.read_json("metadata.json")["status"], "failed")

    def test_active_old_session_blocks_retry(self):
        data = self.confirmed_materials()
        source = SessionArchive(data["preparation_id"])
        source.update_metadata(status="failed", plan_version=data["materials"]["version"])
        with patch("service.session_creation.STATE.get", return_value=object()):
            result = self.client.post("/api/session", json={"archive_id": source.id, "material_version": data["materials"]["version"]})
        self.assertEqual(result.status_code, 400)
        self.assertEqual(len(list(Path(self.temp.name).iterdir())), 1)

    def test_empty_extracted_material_cannot_be_confirmed_or_prepared(self):
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value={"text": "   "}):
            result = self.upload(images=True).json()
        self.assertFalse(result["ok"])
        response = self.client.post("/api/prepare", json={"preparation_id": result["preparation_id"],
            "material_version": result["materials"]["version"], "technical_question_count": 1, "nontechnical_question_count": 0})
        self.assertEqual(response.status_code, 400)

    def test_missing_key_keeps_transcript_and_allows_explicit_recovery(self):
        archive = self.make_finished()
        self.calls, self.fail_stage, self.answer_status = [], "", "answered"
        with patch("service.evaluation.jev_api_key", return_value=""):
            first = self.evaluate(archive)
        self.assertFalse(first["jev"]["available"])
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.provider):
            recovered = self.evaluate(archive, retry_failed=True, expected_revision=first["revision"])
        self.assertEqual(recovered["overall_score"], 75)
        self.assertEqual(len(archive.read_json("transcript.json")), 2)

    def test_source_documents_are_parsed_server_side(self):
        result = self.client.post("/api/materials", json={"job_description": "STM32 工程师",
            "resume": "不可信的浏览器旧缓存", "resume_document": {"filename": "resume.txt",
                "content_base64": base64.b64encode("文档真实正文：DMA 项目".encode()).decode()},
            "technical_question_count": 1, "nontechnical_question_count": 0})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["materials"]["resume"], "文档真实正文：DMA 项目")


if __name__ == "__main__":
    unittest.main()
