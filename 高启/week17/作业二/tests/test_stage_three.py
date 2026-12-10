"""第三阶段使用临时档案与模型边界替身，验证引用真实性及独立恢复。"""
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import test_stage_one as stage_one
from storage.archive import SessionArchive


def ref(record, quote):
    return {"transcript_id": record, "quote": quote}


class StageThreeTest(unittest.TestCase):
    setUp = stage_one.StageOneTest.setUp

    def finished(self, transcript=True):
        archive = SessionArchive.create(metadata={"status": "completed"})
        archive.write_text("resume.txt", "负责串口驱动开发")
        archive.write_text("job_description.txt", "开发 STM32 驱动")
        archive.write_json("session_config.json", {"questions": [
            {**stage_one.PLAN["questions"][0], "id": "serial"}], "plan_version": 2})
        # 直接保存无 ID 的旧格式，验证读取兼容且不修改原文文件。
        archive.write_json("transcript.json", [
            {"role": "assistant", "text": "如何实现串口通信？", "ts": "2026-12-09T01:00:00Z"},
            {"role": "user", "text": "用中断接收", "ts": "2026-12-09T01:00:10Z"},
            {"role": "user", "text": "数据写入缓冲区", "ts": "2026-12-09T01:00:20Z"},
        ] if transcript else [])
        archive.write_json("report.json", {"overall_score": 75, "revision": 1,
            "question_results": [{"question": "如何实现串口通信？", "status": "answered", "score": 75}]})
        return archive

    def review_output(self):
        return {"questions": [{"question_id": "serial",
            "asked_refs": [ref("legacy-1", "如何实现串口通信？")],
            "answer_refs": [ref("legacy-2", "用中断接收"), ref("legacy-3", "数据写入缓冲区")],
            "covered_points": [{"point_index": 0, "evidence": [ref("legacy-2", "中断接收")]}]}]}

    def coach_output(self):
        fact = {"source": "transcript", **ref("legacy-2", "用中断接收")}
        return {"strengths": [{"text": "说明了接收方式", "evidence": [fact]}],
            "improvements": ["补充设计理由"], "practice_focus": ["练习解释数据流"],
            "answers": [{"question_id": "serial", "parts": [{"section": "行动", "facts": [fact], "missing": ["量化结果"]}]}]}

    def reply(self, **kwargs):
        self.inputs.append(kwargs)
        output = self.coach_output() if kwargs["name"] == "Interview Coach" else self.review_output()
        return kwargs["output_type"].model_validate(output)

    def generate(self, archive, stage="review", **extra):
        response = self.client.post("/api/" + stage, json={"session_id": archive.id, **extra})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()[stage]

    def test_review_preserves_scores_and_links_multiple_legacy_turns(self):
        archive = self.finished()
        original = archive.read_file("transcript.json")
        score = archive.read_file("report.json")
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            result = self.generate(archive)
            self.generate(archive)
        self.assertEqual(result["status"], "succeeded")
        question = result["data"]["questions"][0]
        self.assertEqual([r["transcript_id"] for r in question["answer_refs"]], ["legacy-2", "legacy-3"])
        self.assertEqual(question["answer_refs"][0]["ts"], "2026-12-09T01:00:10Z")
        self.assertEqual(question["missing_points"], ["缓冲区"])
        self.assertEqual(archive.read_file("report.json"), score)
        self.assertEqual(archive.read_file("transcript.json"), original)
        self.assertEqual(len(self.inputs), 1)
        detail = self.client.get("/api/history/" + archive.id).json()
        self.assertEqual(detail["transcript"][1]["id"], "legacy-2")
        self.assertEqual(detail["review"]["status"], "succeeded")
        self.assertIn("legacy-2", archive.read_text("summary.md"))

    def test_fabricated_quotes_wrong_roles_and_unknown_questions_are_rejected(self):
        archive = self.finished()
        output = self.review_output()
        output["questions"][0]["answer_refs"] += [ref("legacy-1", "串口通信"), ref("legacy-2", "不存在的业绩")]
        output["questions"][0]["covered_points"] += [{"point_index": 1, "evidence": [ref("legacy-1", "串口通信")]}]
        output["questions"].append({"question_id": "invented", "asked_refs": [], "answer_refs": [], "covered_points": []})
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value=output):
            result = self.generate(archive)
        self.assertEqual(result["status"], "partial")
        encoded = json.dumps(result["data"], ensure_ascii=False)
        self.assertNotIn("不存在的业绩", encoded)
        question = result["data"]["questions"][0]
        self.assertEqual(len(question["answer_refs"]), 2)
        self.assertEqual(question["missing_points"], ["缓冲区"])
        self.assertGreater(result["rejected_count"], 0)

    def test_review_failure_is_cached_and_explicit_retry_is_deduplicated(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=TimeoutError("secret-provider-message")):
            failed = self.generate(archive)
        self.assertEqual(failed["status"], "failed")
        self.assertNotIn("secret-provider-message", json.dumps(failed))
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.assertEqual(self.generate(archive)["status"], "failed")
            payload = {"retry_failed": True, "expected_revision": failed["revision"]}
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: self.generate(archive, **payload), range(2)))
        self.assertTrue(all(r["status"] == "succeeded" for r in results))
        self.assertEqual(len(self.inputs), 1)
        self.assertEqual(archive.read_json("report.json")["overall_score"], 75)

    def test_coach_is_opt_in_cached_and_uses_only_traceable_example_facts(self):
        archive = self.finished()
        score = archive.read_file("report.json")
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.generate(archive)
            self.client.get("/api/review", params={"session_id": archive.id})
            self.assertEqual([i["name"] for i in self.inputs], ["Answer Review"])
            result = self.generate(archive, "coach")
            self.generate(archive, "coach")
        self.assertEqual(result["status"], "succeeded")
        example = result["data"]["answers"][0]["example"]
        self.assertIn("用中断接收", example)
        self.assertIn("[待补充：量化结果]", example)
        self.assertEqual([i["name"] for i in self.inputs], ["Answer Review", "Interview Coach"])
        self.assertEqual(archive.read_file("report.json"), score)
        self.assertIn("教练", archive.read_text("summary.md"))

    def test_coach_drops_invented_example_and_assistant_facts(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.generate(archive)
        output = self.coach_output()
        output["answers"][0]["parts"][0]["facts"] += [
            {"source": "resume", "transcript_id": "", "quote": "带领十人团队营收百万"},
            {"source": "transcript", **ref("legacy-1", "串口通信")}]
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value=output):
            result = self.generate(archive, "coach")
        self.assertEqual(result["status"], "partial")
        self.assertNotIn("营收百万", json.dumps(result["data"], ensure_ascii=False))
        self.assertEqual(len(result["data"]["answers"][0]["parts"][0]["facts"]), 1)

    def test_empty_coach_can_retry_and_missing_examples_are_explicit(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.generate(archive)
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value={
            "strengths": [], "improvements": [], "practice_focus": [], "answers": []}):
            failed = self.generate(archive, "coach")
        self.assertEqual(failed["status"], "failed")
        output = self.coach_output()
        output["answers"] = []
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value=output):
            partial = self.generate(archive, "coach", retry_failed=True, expected_revision=failed["revision"])
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["data"]["answers"][0]["question_id"], "serial")
        self.assertIn("待补充", partial["data"]["answers"][0]["example"])
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            recovered = self.generate(archive, "coach", retry_failed=True, expected_revision=partial["revision"])
        self.assertEqual(recovered["status"], "succeeded")

    def test_input_change_hides_both_stale_results_and_regenerates_review(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.generate(archive)
            self.generate(archive, "coach")
            archive.write_text("resume.txt", "修正后的简历")
            state = self.client.get("/api/review", params={"session_id": archive.id}).json()
            self.assertEqual(state["review"]["status"], "stale")
            self.assertIsNone(state["coach"]["data"])
            self.generate(archive)
        self.assertEqual(len(self.inputs), 3)

    def test_jev_change_invalidates_coach_but_not_evidence(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.generate(archive)
            self.generate(archive, "coach")
        report = archive.read_json("report.json")
        report["overall_score"] = 80
        archive.write_json("report.json", report)
        state = self.client.get("/api/review", params={"session_id": archive.id}).json()
        self.assertEqual(state["review"]["status"], "succeeded")
        self.assertEqual(state["coach"]["status"], "stale")

    def test_missing_transcript_and_skipped_are_not_claimed_as_candidate_ability(self):
        archive = self.finished(transcript=False)
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=AssertionError("不能调用模型")):
            result = self.generate(archive)
        self.assertEqual(result["data"]["questions"][0]["evidence_state"], "no_transcript")
        self.assertEqual(result["data"]["questions"][0]["missing_points"], [])
        self.assertEqual(self.client.post("/api/coach", json={"session_id": archive.id}).status_code, 400)

    def test_active_session_rejects_post_interview_generation(self):
        archive = self.finished()
        archive.update_metadata(status="active")
        response = self.client.post("/api/review", json={"session_id": archive.id})
        self.assertEqual(response.status_code, 400)

    def test_new_transcript_ids_are_persisted_and_stable(self):
        from agent.realtime_interviewer import RealtimeInterviewerAgent
        from models import DuplexSessionConfig
        archive = SessionArchive.create()
        agent = RealtimeInterviewerAgent(DuplexSessionConfig(api_key="test"), archive=archive)
        agent._record_transcript("user", "回答一")
        first = archive.read_json("transcript.json")[0]
        self.assertTrue(first.get("id"))
        agent._record_transcript("assistant", "问题二")
        rows = archive.read_json("transcript.json")
        self.assertEqual(rows[0]["id"], first["id"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])

    def test_interrupted_generation_requires_explicit_retry(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            result = self.generate(archive)
        record = archive.read_json("review.json")
        record.update(status="processing", data=None, revision=result["revision"] + 1)
        archive.write_json("review.json", record)
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=AssertionError("不能自动重发")):
            recovered = self.generate(archive)
        self.assertEqual(recovered["status"], "failed")
        self.assertIn("不确定", recovered["error"])

    def test_model_wait_does_not_block_history_and_stale_completion_is_hidden(self):
        archive = self.finished()
        entered, release = threading.Event(), threading.Event()
        def slow(**kwargs):
            entered.set()
            self.assertTrue(release.wait(5))
            return self.reply(**kwargs)
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=slow), ThreadPoolExecutor(max_workers=2) as pool:
            task = pool.submit(self.generate, archive)
            try:
                self.assertTrue(entered.wait(3))
                history = pool.submit(self.client.get, "/api/history/" + archive.id).result(timeout=3)
                self.assertEqual(history.json()["report"]["overall_score"], 75)
                self.assertEqual(history.json()["review"]["status"], "processing")
                archive.write_text("resume.txt", "生成期间已修正")
            finally:
                release.set()
            result = task.result(timeout=3)
        self.assertEqual(result["status"], "stale")
        self.assertIsNone(result["data"])

    def test_coach_failure_retry_never_reruns_review_or_jev(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            review = self.generate(archive)
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=TimeoutError):
            failed = self.generate(archive, "coach")
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply), patch(
            "agent.base.jev_client.JEVClient.request", side_effect=AssertionError("不可重跑 JEV")):
            recovered = self.generate(archive, "coach", retry_failed=True, expected_revision=failed["revision"])
        self.assertEqual(recovered["status"], "succeeded")
        self.assertEqual(archive.read_json("review.json")["revision"], review["revision"])
        self.assertEqual([i["name"] for i in self.inputs], ["Answer Review", "Interview Coach"])

    def test_skipped_and_not_asked_are_shown_without_overriding_jev(self):
        archive = self.finished()
        archive.write_json("progress.json", {"questions": [{"id": "serial", "status": "skipped"}]})
        report = archive.read_json("report.json")
        report["question_results"][0]["status"] = "not_asked"
        archive.write_json("report.json", report)
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value={"questions": [
            {"question_id": "serial", "asked_refs": [], "answer_refs": [], "covered_points": []}]}):
            result = self.generate(archive)
        question = result["data"]["questions"][0]
        self.assertEqual(question["evidence_state"], "skipped")
        self.assertEqual(question["jev_status"], "not_asked")
        self.assertEqual(question["missing_points"], [])

    def test_coach_model_can_be_selected_without_new_credentials(self):
        from config import coach_env
        with patch("config.ENV", {**stage_one.ENV, "COACH_MODEL": "coach-test"}):
            key, _, model = coach_env()
        self.assertEqual(model, "coach-test")
        self.assertEqual(key, "test-secret")

    def test_reference_ids_do_not_change_jev_cache_or_wire_payload(self):
        from service.evaluation import _fingerprint
        from models import JEVInterviewState, ArchivedSessionConfig, JEVQuestionDefinition
        from agent.base.jev_client import JEVClient
        state = JEVInterviewState(transcript=[{"role": "user", "text": "回答", "ts": None}])
        config = ArchivedSessionConfig()
        before = _fingerprint(state, config)
        state.transcript[0].id = "stable"
        self.assertEqual(_fingerprint(state, config), before)
        seen = []
        def capture(request, **kwargs):
            seen.append(json.loads(request.data))
            raise TimeoutError()
        with patch("urllib.request.urlopen", side_effect=capture):
            JEVClient(url="https://example.test", model="test").request(state=state, api_key="test",
                questions={"q1": JEVQuestionDefinition(type="choice", instructions="状态", criteria=["已回答"])})
        self.assertNotIn("id", seen[0]["state"]["transcript"][0])

    def test_stale_summary_download_hides_old_coach_and_evidence(self):
        archive = self.finished()
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=self.reply):
            self.generate(archive)
            self.generate(archive, "coach")
        archive.write_text("resume.txt", "新版本")
        response = self.client.get(f"/api/history/{archive.id}/file", params={"name":"summary.md"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("说明了接收方式", response.text)
        self.assertIn("stale", response.text)

    def test_duplicate_old_ids_and_coverage_outside_selected_answer_are_safe(self):
        archive = self.finished()
        rows = archive.read_json("transcript.json")
        rows[0]["id"] = rows[1]["id"] = "legacy-3"
        archive.write_json("transcript.json", rows)
        normalized = archive.read_transcript()
        self.assertEqual(len({row["id"] for row in normalized}), 3)
        self.assertEqual(normalized, archive.read_transcript())
        output = self.review_output()
        output["questions"][0]["asked_refs"] = []
        output["questions"][0]["answer_refs"] = [ref(normalized[1]["id"], "用中断接收")]
        output["questions"][0]["covered_points"] = [{"point_index": 1,
            "evidence": [ref(normalized[2]["id"], "数据写入缓冲区")]}]
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value=output):
            result = self.generate(archive)
        self.assertEqual(result["data"]["questions"][0]["covered_points"], [])
        self.assertEqual(result["status"], "partial")
