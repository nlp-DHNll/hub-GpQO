"""校验 resources/faq 的 front-matter、章节与工具映射。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shopbot.utils.faq_loader import FaqValidationError, load_all

FAQ_DIR = Path(__file__).resolve().parents[1] / "resources" / "faq"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="FAQ 格式校验（与启动期 faq_loader 同一套规则）")
    parser.add_argument("--check", action="store_true", help="执行校验，失败时退出码非 0")
    args = parser.parse_args()

    if not args.check:
        parser.print_help()
        return

    try:
        docs = load_all(FAQ_DIR)
    except FaqValidationError as exc:
        for error in exc.errors:
            print(f"[FAIL] {error}", file=sys.stderr)
        sys.exit(1)

    for intent, doc in sorted(docs.items()):
        print(f"[OK] {intent}: {len(doc.sections)} 章节, {len(doc.tool_fallback)} 个工具映射")
    print(f"FAQ 校验通过：{len(docs)} 个文件（{FAQ_DIR}）")


if __name__ == "__main__":
    main()
