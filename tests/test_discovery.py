"""Discoverability surfaces: feature browser, health check, get-started list."""

import asyncio
import json
import subprocess
from pathlib import Path

from breezy_trace.services import doctor
from breezy_trace.services.doctor import Check
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.ui.app import TraceApp
from breezy_trace.ui.features import FEATURES, build_features_text
from breezy_trace.ui.screens.doctor import DoctorScreen
from breezy_trace.ui.screens.features import FeaturesScreen


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.demo as demo_module
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module
    import breezy_trace.ui.actions as actions_module

    monkeypatch.setattr(registry_module, "database_path", lambda: tmp_path / "welcome.sqlite3")
    monkeypatch.setattr(settings_module, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(actions_module, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(demo_module, "data_dir", lambda: tmp_path / "demo-data")
    (tmp_path / "settings.json").write_text('{"tour_done": "on"}', encoding="utf-8")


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


def _screen_text(pilot) -> str:
    import html
    import re

    svg = pilot.app.export_screenshot()
    rows: dict[float, list[tuple[float, str]]] = {}
    for match in re.finditer(r"<text\b([^>]*)>(.*?)</text>", svg, re.S):
        attrs, content = match.group(1), match.group(2)
        x = re.search(r'\bx="([\d.]+)"', attrs)
        y = re.search(r'\by="([\d.]+)"', attrs)
        if not x or not y:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", "", content)).replace("\xa0", " ")
        rows.setdefault(float(y.group(1)), []).append((float(x.group(1)), text))
    return "\n".join(
        "".join(part for _, part in sorted(cells)).rstrip() for _, cells in sorted(rows.items())
    )


# ------------------------------------------------------------------ catalogue


def test_feature_catalogue_is_well_formed() -> None:
    assert FEATURES
    names: set[str] = set()
    for group in FEATURES:
        assert group.title.strip()
        assert group.items
        for item in group.items:
            assert item.name.strip() and item.blurb.strip() and item.how.strip()
            assert item.name not in names, f"duplicate feature name: {item.name}"
            names.add(item.name)


def test_features_text_renders_every_group() -> None:
    text = build_features_text().plain
    for group in FEATURES:
        assert group.title.upper() in text
        for item in group.items:
            assert item.name in text
            assert item.how in text


# ------------------------------------------------------------- feature screen


def test_feature_screen_opens_and_closes(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            pilot.app.action_show_features()
            await _settle(pilot)
            assert isinstance(pilot.app.screen, FeaturesScreen)
            body = str(pilot.app.screen.query_one("#features-body").render())
            assert "MCP server" in body
            await pilot.press("escape")
            await _settle(pilot)
            assert not isinstance(pilot.app.screen, FeaturesScreen)

    asyncio.run(exercise())


# ------------------------------------------------------------------ doctor


def test_doctor_screen_shows_check_results(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    checks = [
        Check("python", "ok", "3.13.0 on win32"),
        Check("database", "warn", "fresh dir"),
        Check("mcp-reach", "ok", "8 tools reachable over stdio"),
    ]
    monkeypatch.setattr(doctor, "run_doctor", lambda registry=None: checks)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            pilot.app.action_run_doctor()
            await _settle(pilot)
            screen = pilot.app.screen
            assert isinstance(screen, DoctorScreen)
            body = str(screen.query_one("#doctor-body").render())
            assert "python" in body and "mcp-reach" in body
            foot = str(screen.query_one("#doctor-foot").render())
            assert "warning" in foot
            await pilot.press("escape")
            await _settle(pilot)

    asyncio.run(exercise())


# ---------------------------------------------------------------- checklist


def test_checklist_shows_until_journal_has_content(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            text = _screen_text(pilot)
            assert "GET STARTED" in text
            assert "Write your first note" in text

            # Fill the journal: every measurable item done -> list disappears.
            project = pilot.app.registry.list_projects()[0]
            store = JournalStore(pilot.app.registry.db_path)
            store.add_note(project, "hello")
            store.add_task(project, "task")
            store.add_decision(project, "topic", "we decided")
            # The AI-tool row counts as done once a client config exists.
            cursor = Path.home() / ".cursor" / "mcp.json"
            cursor.parent.mkdir(parents=True, exist_ok=True)
            cursor.write_text(
                '{"mcpServers": {"breezy-trace": {"command": "breezy-trace"}}}',
                encoding="utf-8",
            )
            pilot.app.action_refresh_view()
            await _settle(pilot)
            text = _screen_text(pilot)
            assert "GET STARTED" not in text

    asyncio.run(exercise())


def test_checklist_dismiss_persists(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            assert "GET STARTED" in _screen_text(pilot)
            pilot.app.action_dismiss_checklist()
            await _settle(pilot)
            assert _settings(tmp_path).get("checklist_dismissed") == "on"
            assert "GET STARTED" not in _screen_text(pilot)

        # A fresh app honours the dismissal too.
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            assert "GET STARTED" not in _screen_text(pilot)

    asyncio.run(exercise())


# ------------------------------------------------------------------ connect


def test_connect_screen_lists_clients_and_wires(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    from breezy_trace.services import connect as connect_service
    from breezy_trace.services.connect import ClientStatus, spec_for
    from breezy_trace.ui.screens.connect import ConnectScreen

    cursor = spec_for("cursor")
    statuses = [
        ClientStatus(spec=spec_for("claude-desktop"), installed=False, configured=False, detail=""),
        ClientStatus(spec=spec_for("claude-code"), installed=False, configured=False, detail=""),
        ClientStatus(spec=cursor, installed=True, configured=False, detail="mcp.json"),
        ClientStatus(spec=spec_for("windsurf"), installed=False, configured=False, detail=""),
    ]
    calls: list[tuple] = []

    def fake_connect(client_id, **kwargs):
        calls.append((client_id, kwargs))
        return ["wrote mcp.json"]

    monkeypatch.setattr(connect_service, "list_clients", lambda: statuses)
    monkeypatch.setattr(connect_service, "connect_client", fake_connect)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            pilot.app.action_connect_ai()
            await _settle(pilot)
            screen = pilot.app.screen
            assert isinstance(screen, ConnectScreen)
            option_list = screen.query_one("#connect-list")
            assert option_list.option_count == 4

            # First client is not installed -> honest refusal, no connect call.
            await pilot.press("enter")
            await _settle(pilot)
            assert "does not look installed" in str(screen.query_one("#connect-result").render())
            assert calls == []

            # 'w' toggles write access; then connect Cursor.
            await pilot.press("w")
            await pilot.press("down")
            await pilot.press("down")
            await pilot.press("enter")
            await _settle(pilot)
            assert calls and calls[0][0] == "cursor"
            assert calls[0][1]["allow_writes"] is True
            body = str(screen.query_one("#connect-result").render())
            assert "Connected Cursor" in body
            await pilot.press("escape")
            await _settle(pilot)
            assert not isinstance(pilot.app.screen, ConnectScreen)

    asyncio.run(exercise())
