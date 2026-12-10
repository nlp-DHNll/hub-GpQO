"""验证准备与各实时入口共享短问题、等待回答和追问预算约束。"""
import unittest
from unittest.mock import Mock

from agent.interview_preparation import InterviewQuestionAgent
from agent.realtime_interviewer_prompt import build_instructions


class QuestionPacingTest(unittest.TestCase):
    def test_all_live_paths_limit_questions_and_wait_for_answer(self):
        for options in ({}, {"topic": "嵌入式", "questions": ["如何组织缓冲区？"]},
                        {"topic": "嵌入式", "questions": ["如何组织缓冲区？"], "single_question": True}):
            with self.subTest(options=options):
                prompt = build_instructions(max_followups=0, **{"topic": "", "questions": [], **options})
                self.assertIn("最多 3 个简短子问", prompt)
                self.assertIn("停止说话，等待候选人回答", prompt)
                self.assertIn("最多追问 0 次", prompt)
                self.assertIn("上限为 0 时不追问", prompt)

    def test_preparation_does_not_pack_all_evidence_into_one_question(self):
        client = Mock()
        client.run_structured.return_value = {"role_title": "嵌入式", "role_summary": "串口开发", "evaluation_criteria": [], "questions": [
            {"category": "technical", "question": "如何接收串口数据？", "focus": "岗位串口接收", "expected_points": ["中断"]}]}
        InterviewQuestionAgent(llm_client=client).generate_plan(
            job_description="串口开发", resume="STM32 项目", technical_question_count=1,
            nontechnical_question_count=0, difficulty="medium")
        instructions = client.run_structured.call_args.kwargs["instructions"]
        self.assertIn("最多 3 个简短子问", instructions)
        self.assertIn("不要把所有考察点塞进题干", instructions)
        self.assertNotIn("并追问架构/关键流程", instructions)
