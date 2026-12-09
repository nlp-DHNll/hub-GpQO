"""二次开发：归档复盘 Skill 的结构、仓库定位与脚本可用性。"""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO_ROOT / "skills" / "voice-interview"
PYTHON = sys.executable


def test_skill_frontmatter_and_referenced_files_exist():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    matched = re.match(r"^---\s*\n(.*?)\n---\s*\n(.+)$", text, re.S)
    assert matched, "SKILL.md 缺少 YAML frontmatter"
    header, body = matched.group(1), matched.group(2)

    assert re.search(r"(?m)^name:\s*voice-interview\s*$", header)
    assert re.search(r"(?m)^description:\s*\S", header)
    assert len(body.strip()) > 200
    assert SKILL_DIR.name == "voice-interview"

    for relative in (
        "scripts/_repo.py",
        "scripts/check_archive.py",
        "scripts/show_report.py",
        "scripts/run_advice.py",
        "references/archive-format.md",
        "references/scoring-rubric.md",
        "references/coaching-playbook.md",
    ):
        assert (SKILL_DIR / relative).is_file(), relative


def test_skill_repo_resolution_prefers_env_then_cwd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("skill_repo_under_test", SKILL_DIR / "scripts" / "_repo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    monkeypatch.delenv("VOICE_INTERVIEW_REPO", raising=False)
    monkeypatch.chdir(REPO_ROOT)
    assert module.repo_root() == REPO_ROOT.resolve()

    monkeypatch.setenv("VOICE_INTERVIEW_REPO", str(REPO_ROOT))
    assert module.repo_root() == REPO_ROOT.resolve()

    monkeypatch.setenv("VOICE_INTERVIEW_REPO", str(tmp_path))
    with pytest.raises(SystemExit):
        module.repo_root()


def test_skill_scripts_read_archive_from_data_dir(tmp_path, monkeypatch):
    from models import ArchivedSessionConfig, InterviewEvaluationReport
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "b" * 32
    archive = archive_module.SessionArchive.create(session_id, {"status": "completed", "title": "脚本验证"})
    archive.write_text("job_description.txt", "后端工程师")
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    archive.write_json("transcript.json", [
        {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
    ])
    archive.write_json("report.json", InterviewEvaluationReport(overall_score=66.0))

    env = {**os.environ, "DATA_DIR": str(tmp_path), "PYTHONIOENCODING": "utf-8"}
    env.pop("VOICE_INTERVIEW_REPO", None)

    def _run(script, *arguments):
        return subprocess.run(
            [PYTHON, str(SKILL_DIR / "scripts" / script), *arguments],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    checked = _run("check_archive.py", session_id)
    assert checked.returncode == 0, checked.stderr or checked.stdout
    assert "校验通过" in checked.stdout

    shown = _run("show_report.py", session_id, "--json")
    assert shown.returncode == 0, shown.stderr or shown.stdout
    payload = json.loads(shown.stdout)
    assert payload["report"]["overall_score"] == 66.0
    assert payload["advice"] is None

    human = _run("show_report.py", session_id)
    assert human.returncode == 0
    assert "66.0" in human.stdout

    helped = _run("run_advice.py", "--help")
    assert helped.returncode == 0
