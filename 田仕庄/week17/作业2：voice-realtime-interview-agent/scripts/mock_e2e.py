#!/usr/bin/env python3
"""Mock 全流程演示：不调用任何外部接口，跑通二次开发的三项功能。

覆盖链路：准备面试 → 模拟通话转写 → 每分钟过程分 → 最终评分 → 面试建议。
外部依赖（语言模型、JEV、豆包语音）全部替换为确定性假实现，产物写入
归档目录，可直接在页面「历史记录」中查看。

用法：
    python scripts/mock_e2e.py                     # 写入临时目录并自检
    python scripts/mock_e2e.py --data-dir data     # 写入 data/，可在页面查看
    python scripts/mock_e2e.py --data-dir data --serve   # 生成后启动页面
"""
import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from models import (  # noqa: E402
    EvaluateInterviewRequest,
    InterviewAdvice,
    InterviewTranscriptEntry,
    JEVInterviewState,
    PrepareInterviewRequest,
)
from storage import archive as archive_module  # noqa: E402
from service import advice as advice_service  # noqa: E402
from service import evaluation as evaluation_service  # noqa: E402
from service import preparation as preparation_service  # noqa: E402
from agent.live_scoring import score_live_snapshot  # noqa: E402
from devtools.fakes import PLAN, TRANSCRIPT, install_stubs  # noqa: E402
from utils.time import now_iso  # noqa: E402


def run(data_dir: Path) -> dict:
    data_dir.mkdir(parents=True, exist_ok=True)
    archive_module.ARCHIVE_ROOT = data_dir
    _, fake_jev = install_stubs()

    prepared = preparation_service.prepare_interview(PrepareInterviewRequest(
        job_description="负责订单服务的设计与稳定性治理，熟悉分布式系统与性能优化。",
        resume="五年 Java 经验，主导过订单服务拆分，接口耗时从 800ms 降到 220ms。",
        title="Mock 演示：后端工程师",
        technical_question_count=2,
        nontechnical_question_count=1,
        difficulty="medium",
    ))
    session_id = prepared.preparation_id
    archive = archive_module.SessionArchive(session_id)
    archive.write_json("session_config.json", {
        "title": PLAN.role_title,
        "questions": [item.model_dump(mode="json") for item in PLAN.questions],
        "evaluation_criteria": "\n".join(PLAN.evaluation_criteria),
    })

    started_at = now_iso()
    entries = [InterviewTranscriptEntry.model_validate(item) for item in TRANSCRIPT]
    archive.write_json("transcript.json", [item.model_dump(mode="json") for item in entries])

    # 模拟两个评分周期：60 秒时只有前两轮对话，120 秒时补全。
    for elapsed, turns in ((60.0, 2), (120.0, 4)):
        record = score_live_snapshot(
            client=fake_jev,
            state=JEVInterviewState(transcript=entries[:turns]),
            api_key="mock-key",
            elapsed_seconds=elapsed,
            turn_count=turns,
        )
        archive.append_jsonl("live_scores.jsonl", record)

    archive.update_metadata(
        status="completed",
        started_at=started_at,
        ended_at=now_iso(),
        duration_seconds=150.0,
        close_reason="mock",
    )

    report = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id)).answers

    deadline = time.time() + 10
    while time.time() < deadline:
        response = advice_service.query_advice(session_id)
        if response.status in ("completed", "failed", "unavailable"):
            break
        time.sleep(0.05)
    advice = InterviewAdvice.model_validate(archive.read_json("advice.json") or {})

    summary = archive.read_text("summary.md")
    assert report.live_trend, "缺少过程分趋势"
    assert len(report.live_trend) == 2, "过程分趋势条数应为 2"
    assert report.overall_score is not None, "缺少最终总分"
    assert advice.available, f"建议未生成：{advice.error or advice}"
    assert advice.summary, "建议缺少总结"
    assert "过程分趋势" in summary, "summary.md 缺少过程分趋势"

    return {
        "session_id": session_id,
        "archive": archive.path,
        "live_points": len(report.live_trend),
        "overall": report.overall_score,
        "advice": advice,
        "jev_calls": fake_jev.calls,
    }


def main():
    parser = argparse.ArgumentParser(description="Mock 全流程演示（不调用外部接口）")
    parser.add_argument("--data-dir", default=str(Path(tempfile.gettempdir()) / "voice_interview_mock"),
                        help="归档目录；传入 data 可直接在页面历史中查看")
    parser.add_argument("--serve", action="store_true", help="生成后启动本地页面，便于查看趋势与建议")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--clean", action="store_true", help="生成前清空归档目录")
    args = parser.parse_args()

    data_dir = Path(args.data_dir).resolve()
    if args.clean and data_dir.name == "data":
        parser.error("--clean 会清空整个归档目录，不能用于 data/，以免删除真实面试记录")
    if args.clean and data_dir.exists():
        shutil.rmtree(data_dir)

    result = run(data_dir)
    advice = result["advice"]
    print("=" * 56)
    print("Mock 全流程完成（未调用任何外部接口）")
    print(f"会话 ID   : {result['session_id']}")
    print(f"归档目录  : {result['archive']}")
    print(f"过程分    : {result['live_points']} 条，JEV 调用 {result['jev_calls']} 次")
    print(f"最终总分  : {result['overall']}")
    print(f"建议      : {advice.summary[:60]}...")
    print(f"建议条数  : 亮点 {len(advice.strengths)} / "
          f"改进 {len(advice.improvements)} / "
          f"逐题 {len(advice.question_advices)}")
    print(f"归档文件  : {len(list(Path(result['archive']).iterdir()))} 个")
    print("=" * 56)

    if args.serve:
        import uvicorn

        from router.app import create_app

        print(f"打开 http://{args.host}:{args.port}/voice-interview/ 后点击「历史记录」查看本次结果")
        uvicorn.run(create_app(), host=args.host, port=args.port)
    elif data_dir.name == "data":
        print("启动 python main_server.py --port 8790 后可在「历史记录」中查看")
    else:
        print(f"提示：改用 --data-dir data 生成到仓库 data/ 后，可在页面历史中查看")


if __name__ == "__main__":
    main()
