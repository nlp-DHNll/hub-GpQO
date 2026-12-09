"""Ensure the repository root is importable when pytest runs from any directory."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def fake_jev():
    """Deterministic JEV stub shared with scripts/mock_e2e.py."""
    from devtools.fakes import FakeJEV

    return FakeJEV()
