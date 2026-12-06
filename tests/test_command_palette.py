"""The Ctrl+P / command palette feature, exercised through real key presses."""

import asyncio
import subprocess
from pathlib import Path

from textual.command import CommandList, CommandPalette

from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.ui.app import TraceApp


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module
    import breezy_trace.ui.actions as actions_module

    monkeypatch.setattr(registry_module, "database_path", lambda: tmp_path / "palette.sqlite3")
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


async def _palette_prompts(app) -> list[str]:
    await pilot_pause(app)
    await app.workers.wait_for_complete()
    screen_workers = getattr(app.screen, "workers", None)
    if screen_workers is not None:
        await screen_workers.wait_for_complete()
    await pilot_pause(app)
    return [str(option.prompt) for option in app.screen.query_one(CommandList).options]


async def pilot_pause(app) -> None:
    # A tiny yield lets Textual process the palette's queued worker results.
    await asyncio.sleep(0)


def test_ctrl_p_opens_the_palette_and_offers_lobby_commands(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _repo(tmp_path / "palette-project")
    registry = ProjectRegistry()
    registry.register(repository, "Palette Project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            await pilot.press("ctrl+p")
            await pilot.pause()
            app = pilot.app
            assert isinstance(app.screen, CommandPalette)
            prompts = await _palette_prompts(app)
            assert any("Go to Palette Project" in prompt for prompt in prompts)
            assert any("Add a repository" in prompt for prompt in prompts)
            assert any("Quit" in prompt for prompt in prompts)
            assert not any("Theme" in prompt for prompt in prompts)
            await pilot.press("escape")
            assert not isinstance(app.screen, CommandPalette)

    asyncio.run(exercise())


def test_colon_opens_the_same_palette(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            await pilot.press("colon")
            await pilot.pause()
            app = pilot.app
            assert isinstance(app.screen, CommandPalette)
            prompts = await _palette_prompts(app)
            assert any("Add a repository" in prompt for prompt in prompts)
            await pilot.press("escape")

    asyncio.run(exercise())
