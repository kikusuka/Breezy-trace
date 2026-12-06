"""First-run tour: shown once on an empty lobby, replayable from the palette."""

import asyncio
import json
import subprocess
from pathlib import Path

from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.ui.app import TraceApp
from breezy_trace.ui.screens.tour import TourScreen


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.demo as demo_module
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module
    import breezy_trace.ui.actions as actions_module

    monkeypatch.setattr(registry_module, "database_path", lambda: tmp_path / "welcome.sqlite3")
    monkeypatch.setattr(settings_module, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(actions_module, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(demo_module, "data_dir", lambda: tmp_path / "demo-data")


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    return path


async def _settle(pilot) -> None:
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def _settings(tmp_path: Path) -> dict:
    path = tmp_path / "settings.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def test_first_run_offers_the_tour_once(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            app = pilot.app
            assert isinstance(app.screen, TourScreen)

            # Walk all five steps, then finish on the last one.
            for _ in range(4):
                await pilot.press("right")
            progress = str(app.screen.query_one("#tour-progress").render())
            assert "Step 5 of 5" in progress
            await pilot.press("escape")
            await _settle(pilot)
            assert not isinstance(app.screen, TourScreen)
            assert _settings(tmp_path).get("tour_done") == "on"

        # A second launch does not repeat the tour.
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            assert not isinstance(pilot.app.screen, TourScreen)

    asyncio.run(exercise())


def test_tour_follows_the_intro_on_a_true_first_run(tmp_path: Path, monkeypatch) -> None:
    """intro=True is the real first-run path: skip the intro, land on the tour."""
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=True).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            await pilot.press("space")  # skip the intro animation
            await _settle(pilot)
            assert isinstance(pilot.app.screen, TourScreen)

    asyncio.run(exercise())


def test_tour_replays_on_demand(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            app = pilot.app
            # Projects already exist: no automatic tour.
            assert not isinstance(app.screen, TourScreen)

            app.action_take_tour()
            await _settle(pilot)
            assert isinstance(app.screen, TourScreen)

            await pilot.press("escape")
            await _settle(pilot)
            assert _settings(tmp_path).get("tour_done") == "on"

    asyncio.run(exercise())


def test_welcome_demo_button_opens_the_packaged_project(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            app = pilot.app
            # Skip the auto tour so the lobby stays in front.
            if isinstance(app.screen, TourScreen):
                await pilot.press("escape")
                await _settle(pilot)
            await pilot.click("#welcome-demo")
            await _settle(pilot)
            assert app.active_project is not None
            assert app.active_project.name == "pomo-demo"
            assert app.current_view == "overview"

    asyncio.run(exercise())
