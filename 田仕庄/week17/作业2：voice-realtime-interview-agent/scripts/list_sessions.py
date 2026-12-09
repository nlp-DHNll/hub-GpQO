#!/usr/bin/env python3
"""列出本地面试归档，按更新时间倒序。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from storage.history import list_archives


def main():
    items = list_archives()
    if not items:
        print("没有找到面试归档，请先完成一次面试准备或通话。")
        return 0
    for item in items:
        title = item.get("title") or "模拟面试"
        print(
            f"{item['session_id']}  "
            f"{item.get('status', '-'):<18} "
            f"{item.get('updated_at') or item.get('created_at') or '-'}  "
            f"{title}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
