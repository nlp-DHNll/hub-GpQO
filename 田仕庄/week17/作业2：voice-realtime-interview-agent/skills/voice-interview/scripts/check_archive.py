#!/usr/bin/env python3
"""校验一场面试归档的必需文件与关键 JSON 结构。"""
import argparse
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _repo import repo_root

REPO_ROOT = repo_root()
sys.path.insert(0, str(REPO_ROOT))

_spec = importlib.util.spec_from_file_location("repo_check_archive", REPO_ROOT / "scripts" / "check_archive.py")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)


def main() -> int:
    parser = argparse.ArgumentParser(description="校验面试归档完整性与关键 JSON 结构")
    parser.add_argument("session_id", help="DATA_DIR 下的 32 位会话 ID")
    args = parser.parse_args()

    problems = _module.check(args.session_id)
    if problems:
        print(f"归档校验失败（{len(problems)} 项）：")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"归档校验通过：{args.session_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
