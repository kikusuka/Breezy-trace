"""Shared test fixtures."""

import os
from pathlib import Path

import pytest

# Snapshot tests must render identically on every OS: force full glyphs and hide
# the old-Windows-console tip before any test module imports breezy_trace.ui.
os.environ["BREEZY_TRACE_GLYPHS"] = "full"
os.environ.setdefault("WT_SESSION", "1")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep every test away from the real user's home folder."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
