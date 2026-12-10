"""验证模型使用短编号选取发言，归档仍保留原始引用与严格校验。"""
import copy
import json
import unittest
from unittest.mock import Mock

from agent.answer_review import AnswerReviewAgent
from service.review_validation import validate_review


class ReviewAgentTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = {"questions": [{"id": "serial", "question": "如何接收？", "expected_points": ["中断"]}],
                         "transcript": [
                             {"id": "a" * 32, "role": "assistant", "text": "欢迎参加面试。"},
                             {"id": "b" * 32, "role": "assistant", "text": "如何接收？"},
                             {"id": "c" * 32, "role": "user", "text": "用中断接收。"}],
                         "progress": {}, "resume": "", "job_description": ""}

    def test_short_reference_ids_are_mapped_back_without_changing_snapshot(self):
        original = copy.deepcopy(self.snapshot)
        output = {"questions": [{"question_id": "serial",
            "asked_refs": [{"transcript_id": "t2", "quote": "如何接收？"}],
            "answer_refs": [{"transcript_id": "t3", "quote": "用中断接收。"}],
            "covered_points": [{"point_index": 0, "evidence": [{"transcript_id": "t3", "quote": "中断"}]}]}]}
        client = Mock()
        client.run_structured.return_value = output
        result = AnswerReviewAgent(client).generate(self.snapshot)
        data, rejected = validate_review(result, self.snapshot)
        self.assertEqual(rejected, 0)
        question = data["questions"][0]
        self.assertEqual(question["asked_refs"][0]["transcript_id"], "b" * 32)
        self.assertEqual(question["answer_refs"][0]["transcript_id"], "c" * 32)
        self.assertEqual(question["covered_points"][0]["evidence"][0]["transcript_id"], "c" * 32)
        model_input = json.loads(client.run_structured.call_args.kwargs["prompt"])
        self.assertEqual([row["transcript_id"] for row in model_input["transcript"]], ["t1", "t2", "t3"])
        self.assertTrue(all("id" not in row for row in model_input["transcript"]))
        self.assertEqual(self.snapshot, original)
        self.assertEqual(output["questions"][0]["answer_refs"][0]["transcript_id"], "t3")

    def test_bad_ids_wrong_roles_and_rewritten_quotes_still_fail_validation(self):
        client = Mock()
        client.run_structured.return_value = {"questions": [{"question_id": "serial", "asked_refs": [],
            "answer_refs": [
                {"transcript_id": "t99", "quote": "用中断接收。"},
                {"transcript_id": "t2", "quote": "如何接收？"},
                {"transcript_id": "t3", "quote": "使用DMA接收。"},
                {"transcript_id": "t3", "quote": "用中断接收。"}], "covered_points": []}]}
        data, rejected = validate_review(AnswerReviewAgent(client).generate(self.snapshot), self.snapshot)
        self.assertEqual(rejected, 3)
        self.assertEqual(len(data["questions"][0]["answer_refs"]), 1)
        self.assertEqual(data["questions"][0]["answer_refs"][0]["transcript_id"], "c" * 32)
