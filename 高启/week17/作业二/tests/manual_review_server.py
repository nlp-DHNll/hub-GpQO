"""用于浏览器冒烟的临时报告服务；模型均为替身，不读取真实档案。"""
import argparse
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from router.app import create_app
from test_stage_three import StageThreeTest
from test_stage_four import StageFourTest


def serve(port, stage):
    """复用测试数据，在退出时清理临时档案与配置替身。"""
    fixture = StageFourTest() if stage == 4 else StageThreeTest()
    fixture.setUp()
    if stage == 4:
        for title in ("串口练习 A", "串口练习 B"):
            archive = fixture.evaluated()
            archive.update_metadata(title=title)
    else:
        fixture.finished()
    def model_reply(**kwargs):
        output = StageThreeTest.coach_output(fixture) if kwargs["name"] == "Interview Coach" else StageThreeTest.review_output(fixture)
        return kwargs["output_type"].model_validate(output)
    try:
        with patch("agent.base.llm_client.LLMClient.run_structured", side_effect=model_reply), patch(
            "agent.base.jev_client.JEVClient.request", side_effect=AssertionError("冒烟服务禁止真实 JEV 请求")):
            uvicorn.run(create_app(), host="127.0.0.1", port=port)
    finally:
        fixture.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--stage", type=int, choices=[3, 4], default=3)
    args = parser.parse_args()
    serve(args.port, args.stage)


if __name__ == "__main__":
    main()
