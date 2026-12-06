"""The exit-note prompt, with a fake clock so no test has to wait two minutes."""

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from textual.widgets import Input

from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.ui.app import TraceApp
from breezy_trace.ui.screens.dialogs import FormScreen


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module
    import breezy_trace.ui.actions as actions_module

    monkeypatch.setattr(registry_module, "database_path", lambda: tmp_path / "exit.sqlite3")
    monkeypatch.setattr(settings_module, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(actions_module, "data_dir", lambda: tmp_path / "data")
    # The first-run tour has dedicated tests; keep it out of these suites.
    (tmp_path / "settings.json").write_text('{"tour_done": "on"}', encoding="utf-8")


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    return path


async def _settle(pilot) -> None:
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def test_lobby_return_after_two_minutes_saves_a_next_time_note(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    start = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    clock = [start]
    repository = _repo(tmp_path / "exit-project")
    project = ProjectRegistry().register(repository, "Exit Project")

    async def exercise() -> None:
        async with TraceApp(project=project, intro=False, now=lambda: clock[0]).run_test(
            size=(120, 36)
        ) as pilot:
            await _settle(pilot)
            app = pilot.app
            assert app.current_view == "overview"
            clock[0] = start + timedelta(seconds=121)

            await pilot.press("escape")
            assert isinstance(app.screen, FormScreen)
            assert "LEAVE A NOTE FOR NEXT TIME?" in str(
                app.screen.query_one("#form-title").render()
            )

            app.screen.query_one("#field-text", Input).value = "carry forward"
            await pilot.press("enter")
            await pilot.pause()

            assert app.current_view == "home"
            entries = JournalStore(app.registry.db_path).list_entries(project)
            assert [(row["title"], row["body"]) for row in entries] == [
                ("Next time", "carry forward")
            ]

    asyncio.run(exercise())


def test_empty_enter_skips_the_note_without_saving(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    start = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    clock = [start]
    repository = _repo(tmp_path / "skip-project")
    project = ProjectRegistry().register(repository, "Skip Project")

    async def exercise() -> None:
        async with TraceApp(project=project, intro=False, now=lambda: clock[0]).run_test(
            size=(120, 36)
        ) as pilot:
            await _settle(pilot)
            clock[0] = start + timedelta(seconds=121)

            await pilot.press("q")
            assert isinstance(pilot.app.screen, FormScreen)
            await pilot.press("enter")
            await pilot.pause()

            entries = JournalStore(pilot.app.registry.db_path).list_entries(project)
            assert entries == []

    asyncio.run(exercise())


def test_exit_note_is_only_asked_once(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    start = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    clock = [start]
    repository = _repo(tmp_path / "once-project")
    project = ProjectRegistry().register(repository, "Once Project")

    async def exercise() -> None:
        async with TraceApp(project=project, intro=False, now=lambda: clock[0]).run_test(
            size=(120, 36)
        ) as pilot:
            await _settle(pilot)
            clock[0] = start + timedelta(seconds=121)
            finished = []
            app = pilot.app

            assert app._offer_exit_note(lambda: finished.append("done"))
            assert isinstance(app.screen, FormScreen)
            await pilot.press("escape")
            await pilot.pause()
            assert finished == ["done"]

            assert not app._offer_exit_note(lambda: finished.append("twice"))
            assert finished == ["done"]

    asyncio.run(exercise())
