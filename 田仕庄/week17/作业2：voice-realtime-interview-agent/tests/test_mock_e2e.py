"""二次开发：Mock 全流程脚本应能在无外部依赖时跑通并生成完整产物。"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mock_e2e_script_runs_without_external_services(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mock_e2e.py"), "--data-dir", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "过程分    : 2 条" in result.stdout
    assert "建议条数" in result.stdout
    sessions = [path for path in tmp_path.iterdir() if path.is_dir()]
    assert len(sessions) == 1
    files = {path.name for path in sessions[0].iterdir()}
    assert {"report.json", "advice.json", "summary.md", "live_scores.jsonl"} <= files
