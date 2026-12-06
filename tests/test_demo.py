"""The packaged demo workspace: build, seed, reuse and rebuild."""

import subprocess
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.services.demo import DEMO_DIRNAME, demo_root, ensure_demo
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.services.visits import list_visits


def _isolate_data(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))


def _git_log(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "log", "--format=%s"], cwd=root, check=True, capture_output=True, text=True
    )
    return result.stdout.splitlines()


def test_ensure_demo_builds_a_seeded_project(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    registry = ProjectRegistry()

    project, created = ensure_demo(registry)

    assert created is True
    assert project.name == DEMO_DIRNAME
    root = demo_root()
    assert (root / ".git").is_dir()
    for relative in (
        "README.md",
        "pomo/__init__.py",
        "pomo/timer.py",
        "pomo/stats.py",
        "pomo/cli.py",
        "tests/test_timer.py",
    ):
        assert (root / relative).is_file(), relative

    subjects = _git_log(root)
    assert len(subjects) == 6
    assert subjects[-1] == "Initial commit: timer core and CLI"

    store = JournalStore(registry.db_path)
    counts = store.project_counts(project)
    assert counts["notes"] == 2
    assert counts["open_tasks"] == 2
    assert counts["done_tasks"] == 1
    assert counts["decisions"] == 2
    assert list_visits(project.id, db_path=registry.db_path)


def test_ensure_demo_is_idempotent(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    registry = ProjectRegistry()

    first, created_first = ensure_demo(registry)
    second, created_second = ensure_demo(registry)

    assert created_first is True
    assert created_second is False
    assert second.id == first.id


def test_ensure_demo_rebuild_wipes_and_reseeds(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    registry = ProjectRegistry()
    first, _ = ensure_demo(registry)
    store = JournalStore(registry.db_path)
    store.add_note(first, "My own note")

    second, created = ensure_demo(registry, rebuild=True)

    assert created is True
    assert second.id != first.id
    # The rebuild replaced the recorded data, then seeded it again.
    titles = {row["title"] for row in store.list_entries(second, 20)}
    assert "My own note" not in titles
    assert "Next up: weekly rollup" in titles


def test_demo_cli_prepares_without_opening(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "demo", "--no-open"])

    def blocking_tui(*_args, **_kwargs):
        raise AssertionError("the TUI was launched")

    monkeypatch.setattr(cli, "_run_tui", blocking_tui)
    cli.main()

    assert "Demo workspace ready" in capsys.readouterr().out
    project = ProjectRegistry().find_by_path(demo_root())
    assert project is not None


def test_demo_cli_opens_the_project(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    calls: list[object] = []
    monkeypatch.setattr(cli, "_run_tui", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "demo"])

    cli.main()

    assert len(calls) == 1
    project = ProjectRegistry().find_by_path(demo_root())
    assert project is not None
