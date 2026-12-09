"""FAQ 加载与校验：启动期规则与 check_faq 共用同一套口径。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from shopbot.utils.faq_loader import FaqValidationError, load_all

REPO_ROOT = Path(__file__).resolve().parents[1]


def _copy_faq(faq_dir: Path, tmp_path: Path) -> Path:
    dst = tmp_path / "faq"
    shutil.copytree(faq_dir, dst)
    return dst


def _errors(exc_info: pytest.ExceptionInfo[FaqValidationError]) -> str:
    return "\n".join(exc_info.value.errors)


def test_loads_all_four_intents(faq_dir: Path) -> None:
    docs = load_all(faq_dir)
    assert set(docs) == {"presale", "aftersale", "logistics", "return"}
    assert docs["return"].tool_fallback == {}
    assert docs["presale"].tool_fallback["check_inventory"] == "stock"
    assert "## stock" in docs["presale"].body


def test_missing_file_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    (dst / "logistics.md").unlink()
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "logistics.md" in _errors(exc_info)
    assert "文件缺失" in _errors(exc_info)


def test_extra_markdown_file_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    (dst / "extra.md").write_text("# extra", encoding="utf-8")
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "未在契约中" in _errors(exc_info)


def test_missing_front_matter_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    (dst / "presale.md").write_text("## recommend\n内容", encoding="utf-8")
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "缺少 YAML front-matter" in _errors(exc_info)


def test_section_declaration_mismatch_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    path = dst / "presale.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("  stock: 库存与补货说明\n", ""),
        encoding="utf-8",
    )
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "sections 与正文" in _errors(exc_info)


def test_tool_without_fallback_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    path = dst / "aftersale.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("  check_warranty: warranty\n", ""),
        encoding="utf-8",
    )
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "tool_fallback 必须覆盖工具集" in _errors(exc_info)


def test_tool_mapping_to_unknown_section_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    path = dst / "aftersale.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  check_warranty: warranty", "  check_warranty: missing_section"
        ),
        encoding="utf-8",
    )
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "不存在的章节 missing_section" in _errors(exc_info)


def test_return_agent_must_use_empty_mapping(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    path = dst / "return_exchange.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "tool_fallback: {}", "tool_fallback:\n  query_order: conditions"
        ),
        encoding="utf-8",
    )
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "空映射" in _errors(exc_info)


def test_invalid_intent_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    path = dst / "presale.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("intent: presale", "intent: refund"),
        encoding="utf-8",
    )
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "front-matter 校验失败" in _errors(exc_info)


def test_unknown_front_matter_key_fails(faq_dir: Path, tmp_path: Path) -> None:
    dst = _copy_faq(faq_dir, tmp_path)
    path = dst / "presale.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("intent: presale", "intent: presale\nunexpected: 1"),
        encoding="utf-8",
    )
    with pytest.raises(FaqValidationError) as exc_info:
        load_all(dst)
    assert "front-matter 校验失败" in _errors(exc_info)


def test_check_faq_cli_passes() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "scripts.check_faq", "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
