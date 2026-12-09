"""二次开发：过程分配置项的读取与边界。"""
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROBE = "import config; print(config.LIVE_SCORE_ENABLED, config.LIVE_SCORE_INTERVAL_SECONDS)"


def _read_settings(**overrides):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **overrides}
    result = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
    enabled, interval = result.stdout.split()
    return enabled, int(interval)


def test_live_score_interval_has_floor_and_env_switch():
    assert _read_settings(LIVE_SCORE_ENABLED="off", LIVE_SCORE_INTERVAL_SECONDS="5") == ("False", 30)
    assert _read_settings(LIVE_SCORE_ENABLED="1", LIVE_SCORE_INTERVAL_SECONDS="120") == ("True", 120)
    assert _read_settings(LIVE_SCORE_ENABLED="no", LIVE_SCORE_INTERVAL_SECONDS="60") == ("False", 60)
