"""The first empty lobby: clickable buttons and the old-console tip."""

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

from textual.widgets import Button

import breezy_trace.ui.actions as actions_module
import breezy_trace.ui.render as render_module
from breezy_trace.ui.app import TraceApp
from breezy_trace.ui.screens.dialogs import FormScreen
from breezy_trace.ui.widgets import ProjectPicker


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module

    monkeypatch.setattr(registry_module, "database_path", lambda: tmp_path / "welcome.sqlite3")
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


def test_first_screen_buttons_open_the_same_actions_as_the_keys(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(render_module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.delenv("WT_SESSION", raising=False)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            app = pilot.app
            assert app.query_one("#welcome-actions").display is True
            for button_id in ("welcome-add", "welcome-new", "welcome-clone"):
                assert app.query_one(f"#{button_id}", Button).display is True

            await pilot.click("#welcome-add")
            assert isinstance(app.screen, ProjectPicker)
            await pilot.press("escape")
            await _settle(pilot)

            await pilot.click("#welcome-new")
            assert isinstance(app.screen, FormScreen)
            await pilot.press("escape")
            await _settle(pilot)

            await pilot.click("#welcome-clone")
            assert isinstance(app.screen, FormScreen)
            await pilot.press("escape")
            await _settle(pilot)

    asyncio.run(exercise())


def test_old_console_tip_can_be_dismissed(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(render_module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.delenv("WT_SESSION", raising=False)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            app = pilot.app
            assert app.query_one("#welcome-hint").display is True
            await pilot.click("#welcome-dismiss-hint")
            assert app.query_one("#welcome-hint").display is False

    asyncio.run(exercise())


def test_welcome_widgets_hide_once_a_project_is_open(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _repo(tmp_path / "opened-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            app = pilot.app
            assert app.query_one("#welcome-actions").display is True
            app._handle_project_pick(repository)
            await _settle(pilot)
            assert app.current_view == "overview"
            assert app.query_one("#welcome-actions").display is False
            assert app.query_one("#welcome-hint").display is False

    asyncio.run(exercise())


def test_unregistered_repository_hides_the_second_hint(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(render_module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.delenv("WT_SESSION", raising=False)
    repository = _repo(tmp_path / "unregistered")

    async def exercise() -> None:
        async with TraceApp(intro=False, unregistered_root=repository).run_test(
            size=(120, 36)
        ) as pilot:
            await _settle(pilot)
            app = pilot.app
            assert "Press o to add it" in str(app.query_one("#content").render())
            assert app.query_one("#welcome-hint").display is False

    asyncio.run(exercise())
