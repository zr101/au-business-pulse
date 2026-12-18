import pytest

from pulse import capture
from pulse.util import Ctx


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    """A run context with a local stand-in for the release, a test key and a synthetic upstream."""
    monkeypatch.setenv("STATE_KEY", "test-only-key")
    monkeypatch.setenv("PULSE_UPSTREAM", str(tmp_path / "up"))
    monkeypatch.setattr(capture, "ROW_FLOORS", {"bn": 1, "co": 1, "abr": 1})
    monkeypatch.setattr(capture, "MAX_ROW_SWING", 1.0)
    monkeypatch.setattr(capture, "MIN_MATCH_SHARE", 0.0)
    monkeypatch.setattr(capture, "MAX_VANISHED_SHARE", 1.0)
    (tmp_path / "up").mkdir()
    (tmp_path / "work").mkdir()
    return Ctx(work=tmp_path / "work", data=tmp_path / "data", remote=tmp_path / "remote")
