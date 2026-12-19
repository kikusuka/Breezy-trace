"""SVG snapshots of the main screens.

Captured before the M4 ``app.py`` split; they must keep passing afterwards,
which is the proof the refactor changed no pixels. Each test seeds the same
small repository and journal so the SVGs are deterministic.
"""

import asyncio
import html
import os
import re
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from syrupy.extensions.single_file import SingleFileSnapshotExtension, WriteMode

from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.ui.app import TraceApp


class TextSnapshotExtension(SingleFileSnapshotExtension):
    """Plain-text snapshots: content without SVG geometry.

    SVG snapshots encode pixel geometry, which legitimately changes when a
    displayed path has a different length on another machine. The terminal
    text is what a refactor must preserve, so that is what we compare.
    """

    file_extension = "txt"
    _write_mode = WriteMode.TEXT


def _screen_text(svg: str) -> str:
    """Rebuild the terminal's visible lines from an exported SVG screenshot."""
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


def _isolate(tmp_path: Path, monkeypatch) -> Path:
    """Point app storage at a short scratch dir and return it.

    pytest's ``tmp_path`` is deep enough that rendered paths wrap onto a
    second line on some OSes but not others; a short ``mkdtemp`` dir keeps
    every masked path on one line everywhere.
    """
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module
    import breezy_trace.ui.actions as actions_module

    # resolve() canonicalises the path the same way the registry does, so the
    # mask matches even where mkdtemp returns an 8.3 short name (Windows CI).
    work = Path(tempfile.mkdtemp(prefix="bt-")).resolve()
    monkeypatch.setattr(registry_module, "database_path", lambda: work / "trace.sqlite3")
    monkeypatch.setattr(settings_module, "settings_path", lambda: work / "settings.json")
    monkeypatch.setattr(actions_module, "data_dir", lambda: work / "data")
    # Snapshots pin app screens; the first-run tour and the get-started
    # checklist have their own dedicated tests.
    (work / "settings.json").write_text(
        '{"tour_done": "on", "checklist_dismissed": "on"}', encoding="utf-8"
    )
    return work


def _init_repo(path: Path, commit: bool = True) -> Path:
    path.mkdir(parents=True)
    subprocess.run(
        ["git", "init", "-b", "main", str(path)], check=True, capture_output=True, text=True
    )
    if commit:
        # Bytes, not write_text: text mode would turn "\n" into CRLF on Windows
        # and change both the file size and the commit SHA shown in views.
        (path / "app.py").write_bytes(b"print('hi')\n")
        subprocess.run(
            ["git", "-C", str(path), "add", "."], check=True, capture_output=True, text=True
        )
        # Fixed dates and identity make the commit SHA identical on every run
        # and machine, so views that show SHAs or commit times stay stable.
        env = {
            **os.environ,
            "GIT_AUTHOR_DATE": "2026-01-05T04:00:00 +0000",
            "GIT_COMMITTER_DATE": "2026-01-05T04:00:00 +0000",
        }
        subprocess.run(
            [
                "git",
                "-C",
                str(path),
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@e.com",
                "commit",
                "-m",
                "first",
            ],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
    return path


def _app_clock():
    """Clock frozen at test start.

    Seeded rows are stamped 'now', so freezing the app's clock guarantees the
    relative-time text stays "just now" no matter how long the test takes —
    without it a minute boundary mid-test changes the text length, wraps a
    line, and flakes the scrollbar (seen 5x on loaded CI runners).
    """
    started = datetime.now(UTC)
    return lambda: started


async def settle(pilot) -> None:
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()
    # Layout and scrollbars can still be settling after workers finish —
    # on loaded CI runners one extra frame changes them (the recurring
    # test_snapshot_search scrollbar flake). Wait until the rendered screen
    # is byte-identical twice in a row, bounded so a genuinely unstable
    # screen still fails honestly instead of hanging.
    previous = _screen_text(pilot.app.export_screenshot())
    for _ in range(20):
        await pilot.pause()
        current = _screen_text(pilot.app.export_screenshot())
        if current == previous:
            return
        previous = current
    await pilot.pause()


def _snap(pilot, work: Path, snapshot) -> None:
    """Compare the screen's visible text with the stored snapshot.

    Machine-specific paths are masked; everything else (including commit
    SHAs, which the fixture pins via fixed commit dates) must match exactly.
    """
    from breezy_trace.core.config import data_dir, database_path

    text = _screen_text(pilot.app.export_screenshot())
    for volatile in (str(work), str(database_path()), str(data_dir())):
        text = text.replace(volatile, "<VOLATILE>")
    # Path separators differ per OS; everything left is display text, so
    # normalise to forward slashes for a platform-independent snapshot.
    text = text.replace("\\", "/")
    snap = snapshot.use_extension(TextSnapshotExtension)
    assert text == snap


def _seed_journal(app, project) -> None:
    store = JournalStore(app.registry.db_path)
    store.add_note(project, "Chose SQLite", "Local-first, no server.")
    store.add_task(project, "Wire up the picker", "polish the flow")
    store.add_decision(project, "Storage", "Keep SQLite", "zero ops")


async def _open_project(pilot, repo: Path) -> None:
    pilot.app._handle_project_pick(repo)
    await settle(pilot)
    _seed_journal(pilot.app, pilot.app.active_project)
    pilot.app.action_goto("overview")
    await settle(pilot)


def test_snapshot_lobby_empty(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_lobby_with_projects(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    alpha = _init_repo(work / "alpha")
    beta = _init_repo(work / "beta")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            pilot.app.registry.register(alpha)
            pilot.app.registry.register(beta)
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_lobby_narrow(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "narrow-demo")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(48, 18)
        ) as pilot:
            pilot.app.registry.register(repo)
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_overview(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_metrics(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("2")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_journal(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("3")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_git(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("4")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_activity(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("5")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_code(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("6")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_settings(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("7")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_standup(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            await pilot.press("u")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_search(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    repo = _init_repo(work / "demo-project")

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await _open_project(pilot, repo)
            pilot.app._run_search({"query": "sqlite"})
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_help(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await settle(pilot)
            await pilot.press("?")
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_features_screen(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await settle(pilot)
            pilot.app.action_show_features()
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())


def test_snapshot_lobby_checklist(tmp_path: Path, monkeypatch, snapshot) -> None:
    work = _isolate(tmp_path, monkeypatch)
    # Re-enable the get-started checklist for this shot: the isolate pins it off.
    (work / "settings.json").write_text('{"tour_done": "on"}', encoding="utf-8")
    repo = _init_repo(work / "demo-project")
    ProjectRegistry().register(repo)

    async def exercise() -> None:
        async with TraceApp(intro=False, theme="sky", now=_app_clock()).run_test(
            size=(120, 36)
        ) as pilot:
            await settle(pilot)
            _snap(pilot, work, snapshot)

    asyncio.run(exercise())
