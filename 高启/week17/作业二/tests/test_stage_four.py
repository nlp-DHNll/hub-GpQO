"""第四阶段测试仅操作临时档案，供应商边界全部替换。"""
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import test_stage_one as stage_one
import test_stage_three as stage_three
from models import JEVResponse
from storage.archive import SessionArchive, _lock_for


class StageFourTest(unittest.TestCase):
    def setUp(self):
        stage_one.StageOneTest.setUp(self)
        for module in ("service.evaluation", "service.comparison"):
            for key, value in (("JEV_MODEL", "test-model"), ("JEV_URL", "https://example.test")):
                mocker = patch(module + "." + key, value)
                mocker.start()
                self.addCleanup(mocker.stop)

    def finished(self):
        archive = stage_three.StageThreeTest.finished(self)
        archive.write_json("plan_settings.json", {"difficulty": "medium"})
        archive.write_json("session_config.json", {**archive.read_json("session_config.json"), "mode": "simulation"})
        archive.update_metadata(title="嵌入式岗位", status="completed")
        return archive

    def jev_reply(self, *, questions, **kwargs):
        self.inputs.append(questions)
        answers = {key: ({"type": "choice", "choice": "answered"} if value.type == "choice" else
                         {"type": "score", "score": 3, "confidence": 0.8}) for key, value in questions.items()}
        return JEVResponse.model_validate({"answers": answers, "model": "test-model"}), ""

    def evaluated(self):
        archive = self.finished()
        (archive.path / "report.json").unlink()
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.jev_reply):
            response = self.client.post("/api/extract", json={"session_id": archive.id})
        self.assertEqual(response.status_code, 200, response.text)
        return archive

    def practice(self, archive):
        response = self.client.post("/api/practice", json={"source_session_id": archive.id, "question_id": "serial"})
        self.assertEqual(response.status_code, 200, response.text)
        return SessionArchive(response.json()["metadata"]["session_id"])

    def test_practice_copies_one_question_without_changing_source_or_calling_model(self):
        source = self.finished()
        before = {name: source.read_file(name) for name in source.list_files()}
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=AssertionError("不应出题")):
            target = self.practice(source)
        self.assertNotEqual(source.id, target.id)
        self.assertEqual(target.read_text("resume.txt"), source.read_text("resume.txt"))
        self.assertEqual(target.read_json("plan.json")["questions"][0]["expected_points"], ["中断", "缓冲区"])
        self.assertEqual(target.read_json("practice.json")["source_plan_version"], 2)
        self.assertFalse((target.path / "transcript.json").exists())
        self.assertEqual(before, {name: source.read_file(name) for name in source.list_files()})

    def test_practice_uses_dedicated_voice_flow_and_locked_plan(self):
        source = self.finished()
        target = self.practice(source)
        plan = target.read_json("plan.json")
        altered = {**plan["questions"][0], "question": "另一题"}
        response = self.client.post("/api/plan/confirm", json={"preparation_id": target.id,
            "material_version": 1, "plan_version": plan["version"], "mode": "practice", "questions": [altered]})
        self.assertEqual(response.status_code, 400)
        configs = []
        def create(config):
            configs.append(config)
            return SimpleNamespace(id=config.archive_id)
        with patch("service.session_creation.STATE.create", side_effect=create):
            response = self.client.post("/api/session", json={"archive_id": target.id, "material_version": 1,
                "plan_version": plan["version"], "opening": "请自我介绍", "closing": "不正确结束语"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("单题", configs[0].instructions)
        self.assertNotIn("面试按四段", configs[0].instructions)
        self.assertNotIn("请自我介绍", configs[0].opening)
        self.assertNotIn("缓冲区", configs[0].instructions)
        self.assertEqual(target.read_json("session_config.json")["assessment_scope"], "single_question")

    def test_practice_response_can_start_and_retry_without_inventing_versions(self):
        source = self.finished()
        response = self.client.post("/api/practice", json={"source_session_id": source.id, "question_id": "q1"})
        self.assertEqual(response.status_code, 200, response.text)
        detail = response.json()
        self.assertEqual(detail["materials"].get("version"), 1)
        request = {"archive_id": detail["metadata"]["session_id"],
                   "material_version": detail["materials"]["version"], "plan_version": detail["plan"]["version"]}
        with patch("service.session_creation.STATE.create", side_effect=lambda config: SimpleNamespace(id=config.archive_id)):
            started = self.client.post("/api/session", json=request)
            self.assertEqual(started.status_code, 200, started.text)
            first = SessionArchive(started.json()["session_id"])
            first.update_metadata(status="failed")
            retried = self.client.post("/api/session", json=request)
        self.assertEqual(retried.status_code, 200, retried.text)
        second = SessionArchive(retried.json()["session_id"])
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(second.read_json("practice.json"), first.read_json("practice.json"))
        self.assertEqual(second.read_json("session_config.json")["assessment_scope"], "single_question")
        self.assertFalse((second.path / "transcript.json").exists())

    def test_delete_protects_retry_root_and_unlinks_deleted_latest(self):
        root, latest = self.finished(), self.finished()
        root.update_metadata(status="failed", latest_session_id=latest.id)
        latest.update_metadata(status="failed", preparation_id=root.id)
        response = self.client.post(f"/api/history/{root.id}/delete", json={"confirm_session_id": root.id})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(root.exists())
        response = self.client.post(f"/api/history/{latest.id}/delete", json={"confirm_session_id": latest.id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(root.read_json("metadata.json").get("latest_session_id"))
        from service.session_creation import _retry_archive
        with root.exclusive():
            replacement = _retry_archive(root, root)
        self.assertTrue(replacement.exists())

    def test_single_question_scoring_never_requests_full_interview_dimensions(self):
        archive = self.finished()
        config = archive.read_json("session_config.json")
        config["assessment_scope"] = "single_question"
        archive.write_json("session_config.json", config)
        (archive.path / "report.json").unlink()
        with patch("agent.base.jev_client.JEVClient.request", side_effect=self.jev_reply):
            response = self.client.post("/api/extract", json={"session_id": archive.id})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()["answers"]
        self.assertIsNone(report["overall_score"])
        self.assertEqual(report["dimension_scores"], [])
        self.assertEqual(report["question_results"][0]["score"], 75)
        self.assertTrue(all(set(questions) == {"q1"} for questions in self.inputs))

    def test_comparison_checks_conditions_and_preserves_missing_dimensions(self):
        first, second = self.evaluated(), self.evaluated()
        def compare():
            response = self.client.get("/api/history/compare", params={"left": first.id, "right": second.id})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()
        result = compare()
        self.assertTrue(result["comparable"], result)
        report = second.read_json("report.json")
        report["dimension_scores"] = report["dimension_scores"][:1]
        second.write_json("report.json", report)
        result = compare()
        self.assertIsNone(result["overall_delta"])
        self.assertTrue(any(row["right"] is None and row["delta"] is None for row in result["dimensions"]))
        report["scoring_version"] = "changed-rule"
        second.write_json("report.json", report)
        result = compare()
        self.assertFalse(result["comparable"])
        self.assertIn("评分", " ".join(result["reasons"]))
        self.assertTrue(all(row["delta"] is None for row in result["dimensions"]))

    def test_old_or_changed_inputs_do_not_claim_comparability(self):
        first, second = self.evaluated(), self.finished()
        response = self.client.get("/api/history/compare", params={"left": first.id, "right": second.id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["comparable"])

    def test_comparison_repeated_points_require_current_evidence_on_both_sides(self):
        first, second = self.evaluated(), self.evaluated()
        output = stage_three.StageThreeTest.review_output(self)
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value=output):
            for archive in (first, second):
                response = self.client.post("/api/review", json={"session_id": archive.id})
                self.assertEqual(response.status_code, 200, response.text)
        params = {"left": first.id, "right": second.id}
        result = self.client.get("/api/history/compare", params=params).json()
        self.assertEqual(result["repeated_missing"][0]["points"], ["缓冲区"])
        self.assertEqual(result["questions"][0]["right"]["answer_refs"][0]["transcript_id"], "legacy-2")
        second.write_json("transcript.json", [])
        result = self.client.get("/api/history/compare", params=params).json()
        self.assertFalse(result["comparable"])
        self.assertEqual(result["repeated_missing"], [])

    def test_comparison_does_not_wait_for_a_busy_archive(self):
        first, second = self.evaluated(), self.evaluated()
        entered, release = threading.Event(), threading.Event()
        def hold():
            with second.exclusive():
                entered.set()
                release.wait(3)
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(hold)
            self.assertTrue(entered.wait(2))
            try:
                response = self.client.get("/api/history/compare", params={"left": first.id, "right": second.id})
                self.assertEqual(response.status_code, 400)
            finally:
                release.set()
            task.result()
        second = self.evaluated()
        second.write_text("job_description.txt", "另一岗位")
        response = self.client.get("/api/history/compare", params={"left": first.id, "right": second.id})
        self.assertFalse(response.json()["comparable"])

    def test_history_filters_and_rename_preserve_transcript(self):
        first, second = self.finished(), self.finished()
        first.update_metadata(title="串口练习", created_at="2026-12-01T00:00:00Z")
        second.update_metadata(title="网络练习", created_at="2026-12-09T00:00:00Z")
        response = self.client.get("/api/history", params={"query": "串口", "status": "completed", "date_to": "2026-12-02"})
        self.assertEqual([r["session_id"] for r in response.json()["items"]], [first.id])
        before = first.read_file("transcript.json")
        response = self.client.post(f"/api/history/{first.id}/rename", json={"title": "复习串口"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(first.read_json("metadata.json")["title"], "复习串口")
        self.assertEqual(first.read_file("transcript.json"), before)
        self.assertEqual(self.client.get("/api/history", params={"date_from": "bad"}).status_code, 400)

    def test_delete_requires_confirmation_and_rejects_active_or_busy_archives(self):
        archive = self.finished()
        url = f"/api/history/{archive.id}/delete"
        self.assertEqual(self.client.post(url, json={"confirm_session_id": "wrong"}).status_code, 400)
        archive.update_metadata(status="active")
        self.assertEqual(self.client.post(url, json={"confirm_session_id": archive.id}).status_code, 400)
        archive.update_metadata(status="completed")
        entered, release = threading.Event(), threading.Event()
        def hold():
            with _lock_for(archive.id + ":review"):
                entered.set()
                release.wait(5)
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(hold)
            self.assertTrue(entered.wait(2))
            try:
                self.assertEqual(self.client.post(url, json={"confirm_session_id": archive.id}).status_code, 400)
            finally:
                release.set()
            task.result()
        response = self.client.post(url, json={"confirm_session_id": archive.id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(archive.path.exists())

    def test_history_mutations_require_access_cookie(self):
        archive = self.finished()
        with patch("router.app.ENV", {"ACCESS_SIGN": "test-access"}):
            url = f"/api/history/{archive.id}/rename"
            response = self.client.post(url, json={"title": "改名"})
            self.assertEqual(response.status_code, 403)
            self.client.cookies.set("_sign", "test-access")
            self.assertEqual(self.client.post(url, json={"title": "改名"}).status_code, 200)

    def test_share_export_is_redacted_opt_in_and_never_changes_archive(self):
        archive = self.evaluated()
        archive.update_metadata(title="姓名：张三 联系电话：13812345678")
        archive.write_text("resume.txt", "姓名：张三\n邮箱：person@example.com\n地址：北京市测试路\n独有简历正文")
        before = {name: archive.read_file(name) for name in archive.list_files()}
        url = f"/api/history/{archive.id}/export"
        response = self.client.post(url, json={})
        self.assertEqual(response.status_code, 200, response.text)
        content = response.json()["content"]
        for value in ["13812345678", "张三", "person@example.com", "独有简历正文", "用中断接收"]:
            self.assertNotIn(value, content)
        full = self.client.post(url, json={"redact": False, "include_resume": True, "include_transcript": True}).json()["content"]
        self.assertIn("独有简历正文", full)
        self.assertIn("用中断接收", full)
        self.assertEqual(before, {name: archive.read_file(name) for name in archive.list_files()})

    def test_practice_materials_and_regeneration_cannot_change_frozen_source(self):
        target = self.practice(self.finished())
        response = self.client.post("/api/materials/confirm", json={"preparation_id": target.id, "material_version": 1,
            "job_description": "改岗位", "resume": "改简历"})
        self.assertEqual(response.status_code, 400)
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=AssertionError("不允许重新出题")):
            response = self.client.post("/api/prepare", json={"preparation_id": target.id, "material_version": 1,
                "technical_question_count": 1, "nontechnical_question_count": 0})
        self.assertEqual(response.status_code, 400)

    def test_single_question_control_finishes_without_candidate_questions(self):
        from agent.realtime_interviewer import RealtimeInterviewerAgent
        from models import DuplexSessionConfig
        archive = self.finished()
        agent = RealtimeInterviewerAgent(DuplexSessionConfig(api_key="test", assessment_scope="single_question",
            closing="本题练习结束，再见。"), archive=archive)
        agent.session_confirmed.set()
        spoken = []
        agent.client = SimpleNamespace(update_instructions=lambda *args: agent.update_confirmed.set())
        with patch.object(agent, "speak", side_effect=spoken.append):
            agent.guide_question(None, [])
        self.assertEqual(spoken, ["本题练习结束，再见。"])

    def test_delete_rejects_path_escape_and_reparse_marker(self):
        from pathlib import Path
        import stat
        archive = self.finished()
        response = self.client.post("/api/history/not-an-id/delete", json={"confirm_session_id": "not-an-id"})
        self.assertEqual(response.status_code, 400)
        original = Path.lstat
        def marked(path):
            if path == archive.path:
                return SimpleNamespace(st_mode=original(path).st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)
        with patch.object(Path, "lstat", marked):
            response = self.client.post(f"/api/history/{archive.id}/delete", json={"confirm_session_id": archive.id})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(archive.exists())
