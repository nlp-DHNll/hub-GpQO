"""FAQ 加载与校验：启动期与 scripts.check_faq 复用同一套规则。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

Intent = Literal["presale", "aftersale", "logistics", "return"]

FAQ_FILES: dict[Intent, str] = {
    "presale": "presale.md",
    "aftersale": "aftersale.md",
    "logistics": "logistics.md",
    "return": "return_exchange.md",
}

AGENT_TOOLS: dict[Intent, frozenset[str]] = {
    "presale": frozenset({"check_inventory", "check_restock"}),
    "aftersale": frozenset({"query_order", "create_ticket", "check_warranty"}),
    "logistics": frozenset({"query_logistics"}),
    "return": frozenset(),
}

_FRONT_MATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)
_HEADING = re.compile(r"^## (\S+)\s*$", re.M)


class FaqValidationError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class FaqMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    sections: dict[str, str]
    tool_fallback: dict[str, str]

    @field_validator("sections")
    @classmethod
    def _sections_not_empty(cls, value: dict[str, str]) -> dict[str, str]:
        if not value:
            raise ValueError("sections 不能为空")
        return value


class FaqDocument(FaqMetadata):
    body: str


def _read_faq(path: Path, expected_intent: Intent) -> FaqDocument:
    text = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(text)
    if not match:
        raise ValueError(f"{path.name}: 缺少 YAML front-matter")

    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path.name}: front-matter 不是合法 YAML（{exc}）") from exc
    if not isinstance(meta, dict):
        raise ValueError(f"{path.name}: front-matter 必须是映射")

    body = match.group(2).strip()
    try:
        doc = FaqDocument.model_validate({**meta, "body": body})
    except ValidationError as exc:
        raise ValueError(f"{path.name}: front-matter 校验失败（{exc.errors()}）") from exc

    if doc.intent != expected_intent:
        raise ValueError(f"{path.name}: intent 应为 {expected_intent}，实际为 {doc.intent}")

    headings = _HEADING.findall(body)
    if len(headings) != len(set(headings)):
        raise ValueError(f"{path.name}: 正文存在重复章节 id")
    if set(headings) != set(doc.sections):
        missing = sorted(set(doc.sections) - set(headings))
        extra = sorted(set(headings) - set(doc.sections))
        raise ValueError(
            f"{path.name}: sections 与正文 ## 章节不一致（缺正文 {missing}，缺声明 {extra}）"
        )

    required_tools = AGENT_TOOLS[expected_intent]
    if set(doc.tool_fallback) != required_tools:
        raise ValueError(
            f"{path.name}: tool_fallback 必须覆盖工具集 {sorted(required_tools) or '空映射'}"
            f"，实际为 {sorted(doc.tool_fallback)}"
        )
    for tool, section in doc.tool_fallback.items():
        if section not in doc.sections:
            raise ValueError(f"{path.name}: 工具 {tool} 映射到不存在的章节 {section}")

    return doc


def load_all(faq_dir: Path) -> dict[Intent, FaqDocument]:
    """加载并校验全部 FAQ，收集所有错误后一次性抛出。"""
    errors: list[str] = []
    docs: dict[Intent, FaqDocument] = {}

    if not faq_dir.is_dir():
        raise FaqValidationError([f"FAQ 目录不存在：{faq_dir}"])

    expected_files = set(FAQ_FILES.values())
    for path in sorted(faq_dir.glob("*.md")):
        if path.name not in expected_files:
            errors.append(f"{path.name}: 未在契约中的 FAQ 文件")

    for intent, filename in FAQ_FILES.items():
        path = faq_dir / filename
        if not path.is_file():
            errors.append(f"{filename}: 文件缺失（intent={intent}）")
            continue
        try:
            docs[intent] = _read_faq(path, intent)
        except ValueError as exc:
            errors.append(str(exc))

    if errors:
        raise FaqValidationError(errors)
    return docs


def main() -> None:
    faq_dir = Path(__file__).resolve().parents[2] / "resources" / "faq"
    for intent, doc in sorted(load_all(faq_dir).items()):
        print(f"{intent}: {', '.join(doc.sections)}")


if __name__ == "__main__":
    main()
