#!/usr/bin/env python3
"""只读输出一场面试的评分、过程分与建议状态。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _repo import repo_root

REPO_ROOT = repo_root()
sys.path.insert(0, str(REPO_ROOT))

from models import InterviewAdvice, InterviewArchiveMetadata, InterviewEvaluationReport
from storage.archive import SessionArchive


def _clock(seconds) -> str:
    try:
        total = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return "—"
    return f"{total // 60:02d}:{total % 60:02d}"


def _print_human(metadata, report, advice) -> None:
    if metadata is not None:
        print(f"会话：{metadata.session_id}")
        print(f"标题：{metadata.title or '模拟面试'} · 状态：{metadata.status} · 时长：{_clock(metadata.duration_seconds)}")
    if report is None:
        print("评分报告：尚未生成（可调用 POST /api/extract 后再查看）")
    else:
        print(f"五维加权分：{report.overall_score if report.overall_score is not None else '—'} / 100")
        dimensions = [f"{item.dimension} {item.score}" for item in report.dimension_scores]
        if dimensions:
            print("维度分：" + "；".join(dimensions))
        statuses = [
            f"Q{index} {item.status} {item.score if item.score is not None else '—'} 分"
            for index, item in enumerate(report.question_results, 1)
        ]
        if statuses:
            print("逐题：" + "；".join(statuses))
        averages = [point.average for point in report.live_trend if point.average is not None]
        if averages:
            print(f"过程分：{len(averages)} 次，均分 {averages[0]:g} → {averages[-1]:g}")

    if advice is None:
        print("面试建议：尚未生成（可运行 run_advice.py）")
    elif advice.available and not advice.error:
        print(f"面试建议：{advice.generated_at or '已生成'}")
        if advice.summary:
            print(f"  总评：{advice.summary}")
        print(f"  亮点 {len(advice.strengths)} 条 · 改进 {len(advice.improvements)} 条 · 逐题 {len(advice.question_advices)} 条 · 练习 {len(advice.action_plan)} 条")
    else:
        print(f"面试建议：生成失败（{advice.error or '未知原因'}）")


def main() -> int:
    parser = argparse.ArgumentParser(description="只读查看一场面试的评分与建议状态")
    parser.add_argument("session_id", help="DATA_DIR 下的 32 位会话 ID")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args()

    try:
        archive = SessionArchive(args.session_id)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not archive.exists():
        print(f"归档不存在：{args.session_id}", file=sys.stderr)
        return 2

    metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
    report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
    advice = archive.read_json("advice.json", model_type=InterviewAdvice)

    if args.json:
        print(json.dumps({
            "metadata": metadata.model_dump(mode="json", exclude_unset=True) if metadata else None,
            "report": report.model_dump(mode="json", exclude_unset=True) if report else None,
            "advice": advice.model_dump(mode="json", exclude_unset=True) if advice else None,
        }, ensure_ascii=False, indent=2))
        return 0

    _print_human(metadata, report, advice)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
