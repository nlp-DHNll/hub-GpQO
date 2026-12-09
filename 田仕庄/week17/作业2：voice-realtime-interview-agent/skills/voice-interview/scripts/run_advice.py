#!/usr/bin/env python3
"""生成或复用一场面试的改进建议（离线，需要语言模型配置）。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _repo import repo_root

REPO_ROOT = repo_root()
sys.path.insert(0, str(REPO_ROOT))

from service.advice import generate_advice


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或复用面试改进建议")
    parser.add_argument("session_id", help="DATA_DIR 下的 32 位会话 ID")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args()

    try:
        advice = generate_advice(args.session_id)
    except ValueError as exc:
        print(f"无法生成建议：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(advice.model_dump(mode="json", exclude_unset=True), ensure_ascii=False, indent=2))
    elif advice.available and not advice.error:
        print(f"建议已生成：{advice.generated_at}")
        if advice.summary:
            print(f"总评：{advice.summary}")
        for item in advice.improvements:
            print(f"- [{item.dimension}] {item.issue} → {item.action}")
        print(f"逐题建议 {len(advice.question_advices)} 条，练习计划 {len(advice.action_plan)} 条。")
    else:
        print(f"建议生成失败：{advice.error or '未知原因'}", file=sys.stderr)

    return 0 if advice.available and not advice.error else 1


if __name__ == "__main__":
    raise SystemExit(main())
