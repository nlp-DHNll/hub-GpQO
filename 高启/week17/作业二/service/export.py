"""生成可编辑的本地分享副本；不写回档案，不发送到外部服务。"""
import re

from storage.archive import SessionArchive
from .review import read_review
from .summary import render_review_summary, STATUS_LABELS


def redact_text(text, resume):
    """只遮盖可识别的直接身份信息，不能代替用户分享前检查。"""
    source = resume + "\n" + text
    names = re.findall(r"(?:姓名|联系人)\s*[:：]\s*([^\s,，;；]{1,30})", source)
    for value in sorted(set(names), key=len, reverse=True):
        text = text.replace(value, "[姓名已隐藏]")
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[邮箱已隐藏]", text)
    text = re.sub(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)", "[电话已隐藏]", text)
    text = re.sub(r"(?<!\d)\d{17}[\dXx](?!\d)", "[证件号已隐藏]", text)
    text = re.sub(r"(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)", "[电话已隐藏]", text)
    text = re.sub(r"((?:住址|家庭地址|地址|身份证号|证件号码)\s*[:：])[^\n]+", r"\1[已隐藏]", text)
    return text


def export_archive(session_id, options):
    """默认排除简历正文和完整转写，证据引用仍可能包含个人信息。"""
    archive = SessionArchive(session_id)
    with archive.exclusive():
        metadata = archive.read_json("metadata.json", {})
        if metadata.get("status") not in {"completed", "failed"}:
            raise ValueError("请选择已结束的面试导出")
        report = archive.read_json("report.json", {}) or {}
        config = archive.read_json("session_config.json", {})
        if not config:
            raise ValueError("缺少最终面试配置")
        state = read_review(session_id)
        single = config.get("assessment_scope") == "single_question"
        lines = ["# " + (metadata.get("title") or "面试练习报告"), "",
                 "日期：" + (metadata.get("created_at") or "未记录")[:10], "",
                 "类型：" + ("单题重练" if single else ("练习模式" if config.get("mode") == "practice" else "模拟模式")), "",
                 "仅用于练习复盘，不代表招聘结论。", "", "## JEV 评分", ""]
        if not single:
            lines += [f"五维加权分：{report.get('overall_score') if report.get('overall_score') is not None else '缺失'} / 100", ""]
        for row in report.get("dimension_scores", []):
            lines += [f"- {row['dimension']}：{row.get('score') if row.get('score') is not None else '缺失'}"]
        lines += ["", "## 题目表现", ""]
        for row in report.get("question_results", []):
            lines += ["### " + row["question"], "", f"状态：{STATUS_LABELS.get(row.get('status'), '待确认')}；得分：{row.get('score') if row.get('score') is not None else '缺失'}", ""]
        lines += render_review_summary(state["review"], state["coach"])
        resume = archive.read_text("resume.txt")
        if options.include_resume:
            lines += ["## 简历正文", "", resume, ""]
        if options.include_transcript:
            lines += ["## 完整转写", ""]
            for row in state["transcript"]:
                lines += [f"{row['id']} · {'候选人' if row['role'] == 'user' else '面试官'} · {row.get('ts') or '时间未记录'}", row["text"], ""]
        content = "\n".join(lines)
        if options.redact:
            content = redact_text(content, resume)
    return {"ok": True, "content": content,
            "notice": "自动脱敏只覆盖可识别的电话、邮箱、证件号和带标签的姓名/地址，不能保证全部识别。请检查并手动修改预览；原始档案下载不脱敏。"}
