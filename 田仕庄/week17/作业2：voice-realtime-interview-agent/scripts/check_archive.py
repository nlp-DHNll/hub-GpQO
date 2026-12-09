#!/usr/bin/env python3
"""校验一场面试归档的文件完整性与关键 JSON 结构。"""
import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from models import (
    ArchivedSessionConfig,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewPlan,
    InterviewTranscriptEntry,
)
from storage.archive import SessionArchive

REQUIRED_FILES = ("metadata.json", "session_config.json", "transcript.json")
TYPED_FILES = {
    "plan.json": InterviewPlan,
    "report.json": InterviewEvaluationReport,
}


def check(session_id: str) -> list[str]:
    try:
        archive = SessionArchive(session_id)
    except ValueError:
        return [f"会话 ID 无效：{session_id}（应为 32 位十六进制）"]
    if not archive.exists():
        return [f"归档不存在：{session_id}"]

    problems = []
    files = set(archive.list_files())
    for name in REQUIRED_FILES:
        if name not in files:
            problems.append(f"缺少必需文件：{name}")
    if archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) is None:
        problems.append("metadata.json 无法解析为归档元数据")
    if archive.read_json("session_config.json", model_type=ArchivedSessionConfig) is None:
        problems.append("session_config.json 无法解析为会话配置")

    for index, item in enumerate(archive.read_json("transcript.json", []) or [], 1):
        try:
            InterviewTranscriptEntry.model_validate(item)
        except ValidationError:
            problems.append(f"transcript.json 第 {index} 条转写结构无效")

    for name, model_type in TYPED_FILES.items():
        if name in files and archive.read_json(name, model_type=model_type) is None:
            problems.append(f"{name} 无法解析")
    return problems


def main():
    parser = argparse.ArgumentParser(description="校验面试归档完整性")
    parser.add_argument("session_id", help="DATA_DIR 下的 32 位会话 ID")
    args = parser.parse_args()

    problems = check(args.session_id)
    if problems:
        print(f"归档校验失败（{len(problems)} 项）：")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"归档校验通过：{args.session_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
