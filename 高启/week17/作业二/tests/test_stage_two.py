"""第二阶段使用真实服务及临时档案，仅替代外部模型/语音传输。"""
import copy
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import test_stage_one as stage_one
from storage.archive import SessionArchive


class StageTwoTest(unittest.TestCase):
    setUp = stage_one.StageOneTest.setUp
    upload = stage_one.StageOneTest.upload
    confirmed_materials = stage_one.StageOneTest.confirmed_materials

    def prepared(self):
        material = self.confirmed_materials()
        payload = {"preparation_id": material["preparation_id"], "material_version": material["materials"]["version"],
                   "technical_question_count": 1, "nontechnical_question_count": 0}
        plan = copy.deepcopy(stage_one.PLAN)
        plan["match_analysis"] = [
            {"requirement": "STM32 开发", "job_quote": "STM32", "resume_quote": "串口中断项目",
             "pending": "项目规模待确认", "possible_followup": "如何组织缓冲区？"},
            {"requirement": "虚构要求", "job_quote": "不存在的岗位要求", "resume_quote": "伪造证据",
             "pending": "", "possible_followup": ""},
            {"requirement": "嵌入式", "job_quote": "STM32", "resume_quote": "未出现的经历",
             "pending": "", "possible_followup": "请补充经历"}]
        with patch("agent.base.llm_client.LLMClient.run_structured", return_value=plan) as provider:
            response = self.client.post("/api/prepare", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertTrue(data["ok"], data)
            self.assertEqual(provider.call_count, 1)
        return payload, data

    def confirm(self, payload, prepared, **extra):
        return self.client.post("/api/plan/confirm", json={
            "preparation_id": payload["preparation_id"], "material_version": payload["material_version"],
            "plan_version": prepared["plan"].get("version", 0), "mode": "practice", "max_followups": 1, **extra})

    def test_unconfirmed_plan_cannot_start_voice(self):
        payload, data = self.prepared()
        with patch("service.session_creation.STATE.create", side_effect=lambda c: SimpleNamespace(id=c.archive_id)):
            response = self.client.post("/api/session", json={"archive_id": payload["preparation_id"],
                "material_version": payload["material_version"]})
        self.assertEqual(response.status_code, 400)

    def test_matching_rejects_fabricated_sources_without_second_generation(self):
        payload, data = self.prepared()
        items = data["plan"].get("match_analysis", [])
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["resume_quote"], "串口中断项目")
        self.assertEqual(items[1]["resume_quote"], "")
        self.assertIn("待确认", items[1]["pending"])
        self.assertTrue(data["plan"]["questions"][0]["id"])

    def test_edited_plan_is_frozen_in_voice_and_evaluation_config(self):
        payload, data = self.prepared()
        questions = copy.deepcopy(data["plan"]["questions"])
        questions[0].update(question="解释 DMA 中断竞态", expected_points=["仅评估可见的私有要点"])
        result = self.confirm(payload, data, questions=questions)
        self.assertEqual(result.status_code, 200, result.text)
        version = result.json()["plan"]["version"]
        captured = []
        def start(config):
            captured.append(config)
            return SimpleNamespace(id=config.archive_id)
        with patch("service.session_creation.STATE.create", side_effect=start):
            response = self.client.post("/api/session", json={"archive_id": payload["preparation_id"],
                "material_version": payload["material_version"], "plan_version": version})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("解释 DMA 中断竞态", captured[0].instructions)
        self.assertNotIn("仅评估可见的私有要点", captured[0].instructions)
        saved = SessionArchive(payload["preparation_id"]).read_json("session_config.json")
        self.assertEqual(saved["questions"][0]["question"], "解释 DMA 中断竞态")
        self.assertEqual(saved["mode"], "practice")
        self.assertEqual(saved["plan_version"], version)

    def test_plan_confirmation_rejects_bad_ids_and_simulation_edits(self):
        payload, data = self.prepared()
        bad = copy.deepcopy(data["plan"]["questions"])
        bad[0]["id"] = "forged"
        self.assertEqual(self.confirm(payload, data, questions=bad).status_code, 400)
        self.assertEqual(self.confirm(payload, data, mode="simulation", questions=data["plan"]["questions"]).status_code, 400)

    def test_stale_plan_cannot_be_confirmed_or_started(self):
        payload, data = self.prepared()
        first = self.confirm(payload, data)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.confirm(payload, data).status_code, 400)
        response = self.client.post("/api/session", json={"archive_id": payload["preparation_id"],
            "material_version": payload["material_version"], "plan_version": data["plan"]["version"]})
        self.assertEqual(response.status_code, 400)

    def test_material_change_invalidates_confirmed_plan(self):
        payload, data = self.prepared()
        result = self.confirm(payload, data)
        self.assertEqual(result.status_code, 200, result.text)
        material = self.client.post("/api/materials/confirm", json={
            "preparation_id": payload["preparation_id"], "material_version": payload["material_version"],
            "job_description": "新岗位", "resume": "新简历"}).json()
        response = self.client.post("/api/session", json={"archive_id": payload["preparation_id"],
            "material_version": material["materials"]["version"], "plan_version": result.json()["plan"]["version"]})
        self.assertEqual(response.status_code, 400)

    def live_agent(self):
        from agent.realtime_interviewer import RealtimeInterviewerAgent
        from models import DuplexSessionConfig
        archive = SessionArchive.create()
        questions = [{**stage_one.PLAN["questions"][0], "id": "stable1"},
                     {**stage_one.PLAN["questions"][0], "id": "stable2", "question": "如何调试 DMA？"}]
        config = DuplexSessionConfig(api_key="test", archive_id=archive.id, questions=questions, max_followups=1)
        archive.write_json("session_config.json", {"questions": questions, "max_followups": 1})
        agent = RealtimeInterviewerAgent(config, archive=archive)
        agent.ready.set()
        return archive, agent

    def test_progress_controls_preserve_transcript_and_deduplicate(self):
        archive, agent = self.live_agent()
        agent._record_transcript("user", "真实候选人回答")
        original_transcript = archive.read_json("transcript.json")
        with patch("service.session.STATE.get", return_value=agent), patch.object(agent, "guide_question", create=True):
            initial = self.client.get("/api/progress", params={"session_id": archive.id})
            self.assertEqual(initial.status_code, 200, initial.text)
            self.assertEqual(initial.json()["progress"]["phase"], "introduction")
            payload = {"session_id": archive.id, "action": "next", "expected_revision": 0}
            with ThreadPoolExecutor(max_workers=2) as executor:
                replies = list(executor.map(lambda _: self.client.post("/api/progress", json=payload), range(2)))
            self.assertTrue(all(r.status_code == 200 for r in replies))
            current = replies[0].json()["progress"]
            self.assertEqual(current["current_question_id"], "stable1")
            self.assertEqual(current["revision"], 1)
            skipped = self.client.post("/api/progress", json={**payload, "action": "skip", "expected_revision": 1,
                "question_id": "stable1"}).json()["progress"]
            self.assertEqual(skipped["questions"][0]["status"], "skipped")
            self.assertEqual(skipped["current_question_id"], "stable2")
        self.assertEqual(archive.read_json("transcript.json"), original_transcript)
        self.assertEqual(len(archive.read_json("progress.json")["events"]), 2)

    def test_control_failure_does_not_fake_advance_or_repeat_same_attempt(self):
        archive, agent = self.live_agent()
        with patch("service.session.STATE.get", return_value=agent), patch.object(agent, "guide_question", create=True, side_effect=TimeoutError()) as send:
            payload = {"session_id": archive.id, "action": "next", "expected_revision": 0}
            first = self.client.post("/api/progress", json=payload)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertFalse(first.json()["ok"])
            self.assertEqual(first.json()["progress"]["current_question_id"], "")
            self.client.post("/api/progress", json=payload)
            self.assertEqual(send.call_count, 1)

    def test_followup_budget_and_completed_progress_are_separate_from_scores(self):
        archive, agent = self.live_agent()
        with patch("service.session.STATE.get", return_value=agent), patch.object(agent, "guide_question", create=True):
            self.client.post("/api/progress", json={"session_id": archive.id, "action": "next", "expected_revision": 0})
            payload = {"session_id": archive.id, "action": "followup", "question_id": "stable1", "expected_revision": 1}
            result = self.client.post("/api/progress", json=payload)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["progress"]["questions"][0]["followups"], 1)
            self.assertEqual(self.client.post("/api/progress", json={**payload, "expected_revision": 2}).status_code, 400)
            self.assertIsNone(archive.read_json("report.json"))

    def test_control_protocol_updates_instructions_then_speaks_without_user_message(self):
        from api.doubao import DoubaoSeeduplexClient
        from models import DuplexSessionConfig
        client = DoubaoSeeduplexClient(api_key="test", connect_id="test")
        sent = []
        with patch.object(client, "send_event", side_effect=lambda event: sent.append(event.model_dump(mode="json"))):
            self.assertTrue(hasattr(client, "update_instructions"), "需要受支持的会话更新适配")
            client.update_instructions(DuplexSessionConfig(api_key="test"), "当前题：串口")
            client.speak("请解释串口中断")
        self.assertEqual([e["type"] for e in sent], ["session.update", "speech_text_buffer.commit"])
        self.assertNotIn("item", sent[0])

    def test_guided_question_is_saved_as_assistant_and_timeout_requires_failed_reconnect(self):
        archive, agent = self.live_agent()
        agent.session_confirmed.set()
        spoken = []
        agent.client = SimpleNamespace(update_instructions=lambda *_: agent.update_confirmed.set(), speak=spoken.append,
                                       close_session=lambda: None)
        agent.guide_question(agent.config.questions[0], [])
        self.assertEqual(spoken, ["如何实现串口通信？"])
        saved = archive.read_json("transcript.json")
        self.assertEqual([(item["role"], item["text"]) for item in saved], [("assistant", "如何实现串口通信？")])
        agent.client.update_instructions = lambda *_: None
        with patch.object(agent.update_confirmed, "wait", return_value=False):
            with self.assertRaises(TimeoutError):
                agent.guide_question(agent.config.questions[1], [])
        with self.assertRaises(ValueError):
            agent.guide_question(agent.config.questions[1], [])
        self.assertEqual(len(spoken), 1)
        agent.close("client")
        self.assertEqual(agent.close_reason, "control_error")

    def test_second_stage_retry_retains_final_plan_and_options(self):
        payload, data = self.prepared()
        confirmed = self.confirm(payload, data).json()["plan"]
        source = SessionArchive(payload["preparation_id"])
        source.update_metadata(status="failed")
        captured = []
        def start(config):
            captured.append(config)
            return SimpleNamespace(id=config.archive_id)
        with patch("service.session_creation.STATE.create", side_effect=start):
            result = self.client.post("/api/session", json={"archive_id": source.id,
                "material_version": payload["material_version"], "plan_version": confirmed["version"]})
        self.assertEqual(result.status_code, 200, result.text)
        target = SessionArchive(result.json()["session_id"])
        self.assertNotEqual(target.id, source.id)
        self.assertEqual(target.read_json("plan_confirmation.json")["mode"], "practice")
        self.assertEqual(captured[0].max_followups, 1)
