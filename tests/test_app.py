import asyncio
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from textual.widgets import Input

from breezy_trace.services import visits
from breezy_trace.services.journal import JournalStore
from breezy_trace.ui import theme
from breezy_trace.ui.app import TraceApp
from breezy_trace.ui.screens.dialogs import ChoiceScreen, FormScreen, HelpScreen
from breezy_trace.ui.screens.intro import IntroScreen
from breezy_trace.ui.screens.map import MapScreen
from breezy_trace.ui.widgets import ProjectPicker


async def settle(pilot) -> None:
    """Let background work (git status, view builders, jobs) finish and the screen repaint."""
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module
    import breezy_trace.services.settings as settings_module
    import breezy_trace.ui.actions as actions_module

    monkeypatch.setattr(registry_module, "database_path", lambda: tmp_path / "trace.sqlite3")
    monkeypatch.setattr(settings_module, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(actions_module, "data_dir", lambda: tmp_path / "data")
    # The first-run tour has dedicated tests; keep it out of these suites.
    (tmp_path / "settings.json").write_text('{"tour_done": "on"}', encoding="utf-8")


def _init_repo(path: Path, commit: bool = False) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True, text=True)
    if commit:
        (path / "app.py").write_text("print('hi')\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(path), "add", "."], check=True, capture_output=True, text=True
        )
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
        )
    return path


def test_lobby_mounts_at_narrow_and_wide_terminal_sizes(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        for size in ((48, 18), (120, 36)):
            async with TraceApp(intro=False).run_test(size=size) as pilot:
                await settle(pilot)
                assert pilot.app.current_view == "home"
                assert pilot.app.query_one("#project-list").display is True
                assert pilot.app.query_one("#tabs").display is False

    asyncio.run(exercise())


def test_opening_a_project_swaps_the_window_to_the_project_page(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "nested" / "sample-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            pilot.app._handle_project_pick(repository)
            await settle(pilot)
            app = pilot.app
            assert Path(app.active_project.path) == repository.resolve()
            assert app.current_view == "overview"
            assert app.query_one("#project-list").display is False
            assert app.query_one("#tabs").display is True
            assert len(app.registry.list_projects()) == 1
            await pilot.press("escape")
            assert app.current_view == "home"
            assert app.query_one("#project-list").display is True
            assert app.query_one("#tabs").display is False

    asyncio.run(exercise())


def test_project_page_records_a_visit_that_closes_in_the_lobby(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "visit-project")
    db = tmp_path / "trace.sqlite3"
    opened = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)

    async def exercise() -> None:
        async with TraceApp(intro=False, now=lambda: opened).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            assert project is not None
            rows = visits.list_visits(project_id=project.id, db_path=db)
            assert len(rows) == 1
            assert rows[0]["opened_at_utc"] == "2026-12-04T12:00:00+00:00"
            assert rows[0]["closed_at_utc"] is None

            await pilot.press("escape")
            await settle(pilot)
            rows = visits.list_visits(project_id=project.id, db_path=db)
            assert len(rows) == 1
            assert rows[0]["closed_at_utc"] == "2026-12-04T12:00:00+00:00"

    asyncio.run(exercise())


def test_number_keys_and_tabs_switch_project_views(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "keys-project", commit=True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            pilot.app._handle_project_pick(repository)
            await settle(pilot)
            await pilot.click("#tab-journal")
            assert pilot.app.current_view == "journal"
            assert "active" in pilot.app.query_one("#tab-journal").classes
            for key, view in (
                ("4", "git"),
                ("5", "activity"),
                ("6", "code"),
                ("8", "settings"),
                ("2", "metrics"),
                ("1", "overview"),
            ):
                await pilot.press(key)
                assert pilot.app.current_view == view
            # The Map tab launches the full-screen map rather than switching panels.
            await pilot.press("7")
            await settle(pilot)
            assert isinstance(pilot.app.screen, MapScreen)
            await pilot.press("escape")
            await settle(pilot)
            await pilot.click("#tab-home")
            assert pilot.app.current_view == "home"

    asyncio.run(exercise())


def test_project_views_need_a_project_and_keys_follow_the_screen(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "keys-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app.action_goto("git")
            assert app.current_view == "home"
            assert app.check_action("open_project", ()) is True
            assert app.check_action("goto", ("home",)) is False
            assert app.check_action("new_note", ()) is False
            assert app.check_action("backup_data", ()) is True
            app._handle_project_pick(repository)
            await settle(pilot)
            assert app.check_action("open_project", ()) is False
            assert app.check_action("goto", ("home",)) is True
            assert app.check_action("new_note", ()) is True

    asyncio.run(exercise())


def test_resume_page_renders_at_narrow_and_wide_sizes(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "resume-project")

    async def exercise() -> None:
        for size in ((60, 24), (140, 40)):
            async with TraceApp(intro=False).run_test(size=size) as pilot:
                pilot.app._handle_project_pick(repository)
                await settle(pilot)
                project = pilot.app.active_project
                store = JournalStore(pilot.app.registry.db_path)
                store.add_task(project, "Wire up the picker")
                store.add_decision(project, "Storage", "Keep SQLite")
                pilot.app.action_goto("overview")
                await settle(pilot)
                _header, left, right = pilot.app._parts["overview"]
                assert "Wire up the picker" in left.plain
                assert "Keep SQLite" in right.plain

    asyncio.run(exercise())


def test_metrics_tab_computes_in_the_background(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "metrics-project", commit=True)

    async def exercise() -> None:
        for size in ((60, 24), (140, 40)):
            async with TraceApp(intro=False).run_test(size=size) as pilot:
                pilot.app._handle_project_pick(repository)
                await settle(pilot)
                await pilot.press("2")
                await pilot.app.workers.wait_for_complete()
                await settle(pilot)
                project = pilot.app.active_project
                _stamp, data = pilot.app._metrics[project.id]
                assert data is not None and data.total_commits == 1
                _header, left, right = pilot.app._parts["metrics"]
                assert "1 total" in left.plain
                assert "Python" in right.plain

    asyncio.run(exercise())


def test_project_list_loads_live_git_state(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "dirty-project")
    (repository / "notes.txt").write_text("untracked\n", encoding="utf-8")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            pilot.app._handle_project_pick(repository)
            await pilot.app.workers.wait_for_complete()
            await settle(pilot)
            status = pilot.app._states[pilot.app.active_project.id]
            assert status.untracked == 1 and not status.clean

    asyncio.run(exercise())


def test_help_opens_from_anywhere_and_closes(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "help-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            await pilot.press("question_mark")
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("escape")
            assert not isinstance(app.screen, HelpScreen)
            await pilot.press("f1")
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("f1")
            assert not isinstance(app.screen, HelpScreen)
            app._handle_project_pick(repository)
            await settle(pilot)
            await pilot.press("question_mark")
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("q")
            assert not isinstance(app.screen, HelpScreen)
            assert app.is_running

    asyncio.run(exercise())


def test_manual_features_save_through_forms(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "forms-project")

    async def fill(pilot, **values: str) -> None:
        form = pilot.app.screen
        assert isinstance(form, FormScreen)
        for key, value in values.items():
            form.query_one(f"#field-{key}", Input).value = value
        form._save()
        await settle(pilot)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            store = JournalStore(app.registry.db_path)

            app.action_new_note()
            await settle(pilot)
            await fill(pilot, title="First note", body="details")
            app.action_new_task()
            await settle(pilot)
            await fill(pilot, title="Ship it", priority="high", due="2030-01-01")
            app.action_new_decision()
            await settle(pilot)
            await fill(pilot, title="Storage", decision="SQLite", context="simple")
            assert app.screen is app._main

            assert [row["title"] for row in store.list_entries(project)] == ["First note"]
            assert [row["title"] for row in store.list_tasks(project, "open")] == ["Ship it"]
            task_row = store.list_tasks(project, "open")[0]
            assert (task_row["priority"], task_row["due"]) == ("high", "2030-01-01")
            assert [row["title"] for row in store.list_decisions(project)] == ["Storage"]

            app.action_complete_task()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            task_id = store.list_tasks(project, "open")[0]["id"]
            app.screen.dismiss(task_id)
            await settle(pilot)
            assert store.list_tasks(project, "open") == []

            app.action_reopen_task()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(task_id)
            await settle(pilot)
            assert [row["id"] for row in store.list_tasks(project, "open")] == [task_id]

    asyncio.run(exercise())


def test_supersede_and_reinstate_decision_flow(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "decisions-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            store = JournalStore(app.registry.db_path)
            old_id = store.add_decision(project, "Old call", "Use callbacks")
            new_id = store.add_decision(project, "New call", "Use await")

            app.action_supersede_decision()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(old_id)
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(new_id)
            await settle(pilot)
            row = next(
                r for r in store.list_decisions(project, status="superseded") if r["id"] == old_id
            )
            assert row["superseded_by"] == new_id

            app.action_reinstate_decision()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(old_id)
            await settle(pilot)
            row = next(r for r in store.list_decisions(project) if r["id"] == old_id)
            assert row["status"] == "active" and row["superseded_by"] is None

    asyncio.run(exercise())


def test_pin_and_edit_note_flow(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "notes-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            store = JournalStore(app.registry.db_path)
            note_id = store.add_note(project, "Draft", "original body")

            # Pin via picker toggles the flag on.
            app.action_pin_note()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(note_id)
            await settle(pilot)
            row = next(r for r in store.list_entries(project) if r["id"] == note_id)
            assert row["pinned"] == 1

            # Editing opens a pre-filled form; saving updates title and body.
            app.action_edit_note()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(note_id)
            await settle(pilot)
            form = app.screen
            assert isinstance(form, FormScreen)
            assert form.query_one("#field-title", Input).value == "Draft"
            form.query_one("#field-title", Input).value = "Draft v2"
            form.query_one("#field-body", Input).value = "edited body"
            form._save()
            await settle(pilot)
            row = next(r for r in store.list_entries(project) if r["id"] == note_id)
            assert row["title"] == "Draft v2" and row["body"] == "edited body"

            # Pinning again toggles it back off.
            app.action_pin_note()
            await settle(pilot)
            app.screen.dismiss(note_id)
            await settle(pilot)
            row = next(r for r in store.list_entries(project) if r["id"] == note_id)
            assert row["pinned"] == 0

    asyncio.run(exercise())


def test_required_form_fields_block_saving(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "required-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            pilot.app._handle_project_pick(repository)
            await settle(pilot)
            pilot.app.action_new_decision()
            await settle(pilot)
            form = pilot.app.screen
            form.query_one("#field-title", Input).value = "Only a topic"
            form._save()
            await settle(pilot)
            assert isinstance(pilot.app.screen, FormScreen)  # still open: decision missing

    asyncio.run(exercise())


def test_background_jobs_run_without_blocking(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "jobs-project", commit=True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            app.action_scan_activity()
            app.action_sync_sessions()
            app.action_index_code()
            await app.workers.wait_for_complete()
            await settle(pilot)
            app.action_goto("home")
            app.action_backup_data()
            await app.workers.wait_for_complete()
            await settle(pilot)
            assert len(list((tmp_path / "data").glob("breezy-trace-backup-*.sqlite3"))) == 1

    asyncio.run(exercise())


def test_theme_switches_and_is_remembered(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "theme-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            assert theme.current_theme() == "midnight"
            dark_bg = theme.PALETTE["bg"]
            app._handle_project_pick(repository)
            await settle(pilot)
            app.action_cycle_theme()
            await settle(pilot)
            first = theme.next_theme("midnight")
            assert theme.current_theme() == first and theme.PALETTE["bg"] != dark_bg
            assert app.current_view == "overview"
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            assert theme.current_theme() == first  # remembered
            names = list(theme.THEMES)
            start = names.index(first)
            seen = []
            for _ in theme.THEMES:
                pilot.app.action_cycle_theme()
                await settle(pilot)
                seen.append(theme.current_theme())
            assert seen == names[start + 1 :] + names[: start + 1]
            assert theme.current_theme() == first

    asyncio.run(exercise())


def test_background_state_loads_while_the_intro_is_showing(tmp_path: Path, monkeypatch) -> None:
    """Regression: results must land on the main screen even with the intro on top."""
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "behind-the-intro")
    import breezy_trace.services.registry as registry_module

    registry_module.ProjectRegistry().register(repository)

    async def exercise() -> None:
        async with TraceApp(intro=True).run_test(size=(120, 36)) as pilot:
            assert isinstance(pilot.app.screen, IntroScreen)
            await pilot.app.workers.wait_for_complete()
            total, loaded, _attention, colors = pilot.app.boot_status()
            assert (total, loaded) == (1, 1)
            assert colors[0] is not None
            await pilot.pause(0.5)
            art = pilot.app.screen.query_one("#intro-art")
            rendered = str(art.render())
            assert "B R E E Z Y" in rendered or "█" in rendered
            assert "~" in rendered or "≈" in rendered

    asyncio.run(exercise())


def test_intro_hides_waves_for_achromatic_themes(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    (tmp_path / "settings.json").write_text(
        '{"tour_done": "on", "theme": "mono"}', encoding="utf-8"
    )

    async def exercise() -> None:
        async with TraceApp(intro=True).run_test(size=(120, 36)) as pilot:
            assert isinstance(pilot.app.screen, IntroScreen)
            art = pilot.app.screen.query_one("#intro-art")
            rendered = str(art.render())
            assert "≈" not in rendered

    asyncio.run(exercise())


def test_intro_plays_on_launch_and_any_key_skips_it(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=True).run_test(size=(120, 36)) as pilot:
            await settle(pilot)
            assert isinstance(pilot.app.screen, IntroScreen)
            await pilot.press("f1")  # help must not stack on top of the intro
            assert isinstance(pilot.app.screen, IntroScreen) or pilot.app.screen is pilot.app._main
            await pilot.press("x")
            await settle(pilot)
            assert not isinstance(pilot.app.screen, IntroScreen)
            assert pilot.app.current_view == "home"

    asyncio.run(exercise())


def test_intro_ends_by_itself_and_fits_a_small_terminal(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=True).run_test(size=(48, 18)) as pilot:
            for _ in range(150):
                await pilot.pause(0.04)
                if not isinstance(pilot.app.screen, IntroScreen):
                    break
            assert not isinstance(pilot.app.screen, IntroScreen)

    asyncio.run(exercise())


def test_footer_keys_are_contextual_but_every_key_stays_live(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "ctx-project", commit=True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            for view, shown in (
                ("code", "index_code"),
                ("activity", "scan_activity"),
                ("activity", "sync_sessions"),
                ("settings", "backup_data"),
            ):
                app.action_goto(view)
                assert app.check_action(shown, ()) is True
                assert app.check_action(shown + "_any", ()) is False
            app.action_goto("journal")
            for action in ("index_code", "scan_activity", "sync_sessions", "backup_data"):
                assert app.check_action(action, ()) is False
                assert app.check_action(action + "_any", ()) is True  # key still works here

    asyncio.run(exercise())


def test_search_spans_every_project_and_returns_to_the_lobby(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "search-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            JournalStore(app.registry.db_path).add_note(
                app.active_project, "Picker redesign", "wide layout"
            )
            app.action_search()
            await settle(pilot)
            form = app.screen
            assert isinstance(form, FormScreen)
            form.query_one("#field-query", Input).value = "picker"
            form._save()
            await settle(pilot)
            assert app.current_view == "search"
            assert app.query_one("#project-list").display is True
            assert app.query_one("#tabs").display is False
            assert len(app._last_search[1]) == 1
            assert "Picker redesign" in app._search_text().plain
            await pilot.press("escape")
            assert app.current_view == "home"

    asyncio.run(exercise())


def test_search_narrow_field_filters_by_kind(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "narrow-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            store = JournalStore(app.registry.db_path)
            store.add_note(app.active_project, "sqlite notes", "body")
            store.add_task(app.active_project, "sqlite migration", "details")

            app.action_search()
            await settle(pilot)
            form = app.screen
            assert isinstance(form, FormScreen)
            form.query_one("#field-query", Input).value = "sqlite"
            form.query_one("#field-narrow", Input).value = "kind:task"
            form._save()
            await settle(pilot)
            rows = app._last_search[1]
            assert len(rows) == 1 and rows[0]["kind"] == "task"
            assert "kind:task" in app._last_search[0]

    asyncio.run(exercise())


def test_resume_shows_what_changed_since_the_project_was_last_opened(
    tmp_path: Path, monkeypatch
) -> None:
    from datetime import UTC, datetime, timedelta

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "digest-project", commit=True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(140, 40)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            # Backdate the open visit into a closed one from three hours ago so
            # the welcome-back block has a "since then" window to summarise.
            from breezy_trace.core.database import connect

            opened = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
            closed = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
            with connect(app.registry.db_path) as connection, connection:
                connection.execute(
                    """UPDATE visits SET opened_at_utc = ?, closed_at_utc = ?
                       WHERE project_id = ? AND closed_at_utc IS NULL""",
                    (opened, closed, project.id),
                )
            app.action_goto("overview")
            await settle(pilot)
            left = app._parts["overview"][1].plain
            assert "Since then:" in left and "1 commit" in left

    asyncio.run(exercise())


def test_git_and_code_tabs_render_graph_and_charts(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "graph-project", commit=True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            app.action_index_code()
            await app.workers.wait_for_complete()
            await settle(pilot)
            app.action_goto("git")
            await settle(pilot)
            assert app.current_view == "git"
            assert "BRANCH GRAPH" in app._main.query_one("#content").render().plain
            app.action_goto("code")
            await settle(pilot)
            assert app.current_view == "code"

    asyncio.run(exercise())


def test_handoff_export_writes_a_markdown_file(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "handoff-project", commit=True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            app.action_export_handoff()
            await app.workers.wait_for_complete()
            await settle(pilot)
            files = list((tmp_path / "data" / "handoffs").glob("handoff-handoff-project-*.md"))
            assert len(files) == 1
            assert "# handoff-project: handoff" in files[0].read_text(encoding="utf-8")

    asyncio.run(exercise())


def test_dependency_map_and_todo_import_and_editor_keys(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "deps-project")
    (repository / "pkg").mkdir()
    (repository / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repository / "pkg" / "a.py").write_text(
        "from pkg import b\n# TODO: wire a\n", encoding="utf-8"
    )
    (repository / "pkg" / "b.py").write_text("import os\n", encoding="utf-8")
    (repository / "main.py").write_text("import pkg.a\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(repository), "add", "."], check=True, capture_output=True, text=True
    )

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            app.action_index_code()
            await app.workers.wait_for_complete()
            await settle(pilot)
            app.action_goto("code")
            await settle(pilot)
            rendered = app._main.query_one("#content").render().plain
            assert "DEPENDENCY MAP" in rendered and "main" in rendered and "pkg.a" in rendered

            app.action_goto("metrics")
            await settle(pilot)
            assert app.check_action("import_todos", ()) is True
            app.action_import_todos()
            await app.workers.wait_for_complete()
            await settle(pilot)
            titles = [
                row["title"]
                for row in JournalStore(app.registry.db_path).list_tasks(app.active_project)
            ]
            assert any("TODO: wire a" in title for title in titles)

            app.action_goto("journal")
            assert app.check_action("new_note_editor", ()) is True
            assert app.check_action("import_todos", ()) is False
            assert app.check_action("import_todos_any", ()) is True

    asyncio.run(exercise())


def test_standup_view_lists_projects_and_cycles_its_window(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "standup-project", commit=True)
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.email", "t@e.com"],
        check=True,
        capture_output=True,
        text=True,
    )

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            JournalStore(app.registry.db_path).add_task(app.active_project, "Finish the dialog")
            assert app.check_action("standup", ()) is False  # footer shows it in the lobby
            assert app.check_action("standup_any", ()) is True  # but the key works here
            await pilot.press("u")
            assert app.current_view == "standup"
            assert app.query_one("#project-list").display is True
            text = app._standup_text().plain
            assert (
                "last 24 hours" in text
                and "standup-project" in text
                and "Finish the dialog" in text
            )
            await pilot.press("u")
            assert app._standup_days == 3 and "last 3 days" in app._standup_text().plain
            await pilot.press("escape")
            assert app.current_view == "home"
            assert app.check_action("standup", ()) is True

    asyncio.run(exercise())


def _register_with_origin(registry_module, repository: Path, url: str) -> None:
    subprocess.run(
        ["git", "-C", str(repository), "remote", "add", "origin", url],
        check=True,
        capture_output=True,
        text=True,
    )
    registry_module.ProjectRegistry().register(repository)


def test_remove_project_asks_first_and_never_touches_files(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module
    from breezy_trace.ui.screens.dialogs import ConfirmScreen

    _isolate(tmp_path, monkeypatch)
    keep = _init_repo(tmp_path / "keep-me")
    drop = _init_repo(tmp_path / "drop-me")
    registry = registry_module.ProjectRegistry()
    registry.register(keep)
    doomed = registry.register(drop)
    JournalStore(registry.db_path).add_note(doomed, "A note that will go")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._highlighted = doomed.id
            app.action_remove_project()
            await settle(pilot)
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("escape")  # cancelling changes nothing
            await settle(pilot)
            assert len(app.registry.list_projects()) == 2

            app.action_remove_project()
            await settle(pilot)
            app.screen.dismiss(True)
            await settle(pilot)
            assert [p.name for p in app.registry.list_projects()] == ["keep-me"]
            assert app.query_one("#project-table").row_count == 1
            assert JournalStore(app.registry.db_path).totals()["notes"] == 0
            assert (drop / ".git").exists()  # the repository itself is untouched
            assert app.check_action("remove_project", ()) is True
            app._handle_project_pick(keep)
            await settle(pilot)
            assert app.check_action("remove_project", ()) is False  # lobby only

    asyncio.run(exercise())


def test_resume_shows_where_the_project_lives_and_w_opens_it(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module
    import breezy_trace.ui.actions as actions_module

    _isolate(tmp_path, monkeypatch)
    hosted = _init_repo(tmp_path / "hosted")
    local_only = _init_repo(tmp_path / "local-only")
    _register_with_origin(registry_module, hosted, "git@github.com:example/hosted.git")
    opened: list[str] = []
    monkeypatch.setattr(actions_module.webbrowser, "open", lambda url: opened.append(url) or True)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(hosted)
            await settle(pilot)
            assert "GitHub · example/hosted" in app._parts["overview"][0].plain
            app.action_open_web()
            assert opened == ["https://github.com/example/hosted"]

            app._handle_project_pick(local_only)
            await settle(pilot)
            assert "Local only" in app._parts["overview"][0].plain
            app.action_open_web()
            assert opened == [
                "https://github.com/example/hosted"
            ]  # nothing opened for a local-only repo

    asyncio.run(exercise())


def test_slow_git_never_blocks_the_interface(tmp_path: Path, monkeypatch) -> None:
    """Regression: a slow repository used to freeze every key until its Git calls finished."""
    import threading

    import breezy_trace.services.git as git_module
    import breezy_trace.ui.screens.git as git_view_module
    import breezy_trace.ui.screens.overview as overview_module
    import breezy_trace.ui.state as state_module

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "slow-project", commit=True)
    real = git_module.inspect_status

    inspect_event = threading.Event()

    def slow(path):
        # Block until the test sets the event (with a 20s safety timeout).
        inspect_event.wait(timeout=20.0)
        return real(path)

    for module in (overview_module, git_view_module, state_module):
        monkeypatch.setattr(module, "inspect_status", slow)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            # While Git is still blocked, the UI must keep answering.
            assert app.current_view == "overview"
            assert "Loading" in app._main.query_one("#content").render().plain
            await pilot.press("t")  # keys work while the page is still loading
            assert isinstance(app.screen, FormScreen)
            app.screen.dismiss(None)
            await settle(pilot)
            # Let Git finish and confirm the project name eventually appears.
            inspect_event.set()
            await settle(pilot)
            assert "slow-project" in app._parts["overview"][0].plain

    asyncio.run(exercise())


def test_project_keys_explain_themselves_in_the_lobby(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "hint-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            assert app.check_action("need_project", ("t",)) is True
            assert app.check_action("need_project", ("n",)) is False  # n = New project here
            assert (
                app.check_action("new_project", ()) is True
                and app.check_action("clone_project", ()) is True
            )
            await pilot.press("t")  # must not raise or open anything
            assert app.screen is app._main
            app._handle_project_pick(repository)
            await settle(pilot)
            assert app.check_action("need_project", ("t",)) is False
            assert (
                app.check_action("new_project", ()) is False
                and app.check_action("clone_project", ()) is False
            )

    asyncio.run(exercise())


def test_new_project_creates_registers_and_opens_it(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app.action_new_project()
            await settle(pilot)
            form = app.screen
            assert isinstance(form, FormScreen)
            form.query_one("#field-name", Input).value = "brand-new"
            form.query_one("#field-parent", Input).value = str(workspace)
            form._save()
            await settle(pilot)
            assert (workspace / "brand-new" / ".git").is_dir()
            assert app.active_project.name == "brand-new" and app.current_view == "overview"
            assert app.query_one("#project-table").row_count == 1
            assert [p.name for p in app.registry.list_projects()] == ["brand-new"]

    asyncio.run(exercise())


def test_clone_project_adds_the_clone_to_the_lobby(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    source = _init_repo(tmp_path / "source", commit=True)
    bare = tmp_path / "remote" / "cool-repo.git"
    bare.parent.mkdir()
    subprocess.run(
        ["git", "clone", "-q", "--bare", str(source), str(bare)],
        check=True,
        capture_output=True,
        text=True,
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._start_clone({"url": str(bare), "parent": str(workspace)})
            await settle(pilot)
            assert (workspace / "cool-repo" / "app.py").exists()
            assert app.active_project.name == "cool-repo"
            assert app.query_one("#project-table").row_count == 1
            app._start_clone(
                {"url": str(bare), "parent": str(workspace)}
            )  # already there: reported, not crashed
            await settle(pilot)
            assert len(app.registry.list_projects()) == 1

    asyncio.run(exercise())


def test_open_in_offers_editor_folder_and_terminal(tmp_path: Path, monkeypatch) -> None:
    from breezy_trace.services import launchers
    from breezy_trace.ui.screens.dialogs import ChoiceScreen

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "open-in-project")
    started: list[list[str]] = []
    monkeypatch.setattr(launchers, "_spawn", lambda command, cwd=None: started.append(command))
    monkeypatch.setattr(launchers, "editor_command", lambda *a, **k: ["/usr/bin/code"])

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            assert app.check_action("open_in", ()) is True  # shown on Resume
            app.action_goto("journal")
            assert (
                app.check_action("open_in", ()) is False
                and app.check_action("open_in_any", ()) is True
            )
            app.action_goto("overview")
            await settle(pilot)
            app.action_open_in()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss("editor")
            await settle(pilot)
            assert (
                started
                and started[-1][0] == "/usr/bin/code"
                and started[-1][1] == str(repository.resolve())
            )

    asyncio.run(exercise())


def test_run_lists_detected_commands_and_explains_when_there_are_none(
    tmp_path: Path, monkeypatch
) -> None:
    from breezy_trace.services.runners import RunCommand
    from breezy_trace.ui.screens.dialogs import ChoiceScreen

    _isolate(tmp_path, monkeypatch)
    bare = _init_repo(tmp_path / "bare-project")
    testable = _init_repo(tmp_path / "testable-project")
    (testable / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(bare)
            await settle(pilot)
            app.action_run_command()
            await settle(pilot)
            assert app.screen is app._main  # nothing detected: explained, no dialog

            app._handle_project_pick(testable)
            await settle(pilot)
            assert (
                "RUN HERE" in app._parts["overview"][1].plain
                and "pytest" in app._parts["overview"][1].plain
            )
            app.action_run_command()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(None)
            await settle(pilot)
            # a missing program is reported, never crashes the UI
            missing = RunCommand("x", ("definitely-missing-program-xyz",), "test")
            app._run_chosen(app.active_project, [missing], "0")
            await settle(pilot)
            assert app.screen is app._main

    asyncio.run(exercise())


def test_resume_lists_the_changed_files(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "changes-project", commit=True)
    (repository / "app.py").write_text("print('changed')\n", encoding="utf-8")
    (repository / "brand new.txt").write_text("x", encoding="utf-8")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            left = app._parts["overview"][1].plain
            assert "M  app.py" in left and "?  brand new.txt" in left

    asyncio.run(exercise())


def test_adding_a_plain_folder_offers_to_create_a_repository(tmp_path: Path, monkeypatch) -> None:
    from breezy_trace.ui.screens.dialogs import ConfirmScreen

    _isolate(tmp_path, monkeypatch)
    plain = tmp_path / "plain-folder"
    plain.mkdir()
    (plain / "notes.txt").write_text("mine", encoding="utf-8")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(plain)
            await settle(pilot)
            assert isinstance(app.screen, ConfirmScreen)
            app.screen.dismiss(False)  # declining changes nothing
            await settle(pilot)
            assert not (plain / ".git").exists() and app.registry.list_projects() == []

            app._handle_project_pick(plain)
            await settle(pilot)
            app.screen.dismiss(True)
            await settle(pilot)
            assert (plain / ".git").is_dir() and app.active_project.name == "plain-folder"
            assert (plain / "notes.txt").read_text(encoding="utf-8") == "mine"

    asyncio.run(exercise())


def test_lobby_warns_about_a_registered_home_folder(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module

    _isolate(tmp_path, monkeypatch)
    stray = _init_repo(tmp_path / "stray")
    registry_module.ProjectRegistry().register(stray)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: stray))

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            await settle(pilot)
            app = pilot.app
            assert app.query_one("#project-table").row_count == 1
            text = app._home().plain
            assert "stray is your home folder, not a project." in text
            assert "Highlight it and press Delete" in text
            assert "your files are not touched." in text

    asyncio.run(exercise())


def test_lobby_hint_prefills_the_open_dialog(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repo = _init_repo(tmp_path / "suggested")

    async def exercise() -> None:
        async with TraceApp(intro=False, unregistered_root=repo).run_test(size=(120, 36)) as pilot:
            await settle(pilot)
            text = pilot.app._home().plain
            assert "This folder is a Git repository that is not in Breezy Trace yet." in text
            assert "Press o to add it." in text
            pilot.app.action_open_project()
            await pilot.pause()
            assert isinstance(pilot.app.screen, ProjectPicker)
            assert pilot.app.screen.query_one("#folder-path", Input).value == str(repo)
            pilot.app.screen.dismiss(None)
            await pilot.pause()

    asyncio.run(exercise())


def test_lobby_sort_and_filter_cycle(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module

    _isolate(tmp_path, monkeypatch)
    zebra = _init_repo(tmp_path / "zebra")
    alpha = _init_repo(tmp_path / "alpha")
    mid = _init_repo(tmp_path / "mid")
    (zebra / "dirty.txt").write_text("x", encoding="utf-8")  # attention: untracked
    registry = registry_module.ProjectRegistry()
    ids = {
        p.name: p.id
        for p in (registry.register(zebra), registry.register(alpha), registry.register(mid))
    }

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            await settle(pilot)
            await app.workers.wait_for_complete()
            await settle(pilot)
            table = app.query_one("#project-table")
            # name sort puts alpha first regardless of registration order
            app.action_cycle_lobby_sort()  # recent -> name
            await settle(pilot)
            assert table.ordered_rows[0].key.value == ids["alpha"]
            assert app._lobby_sort == "name"
            app.action_cycle_lobby_sort()  # name -> attention
            await settle(pilot)
            # attention sort floats the dirty project to the top
            assert table.ordered_rows[0].key.value == ids["zebra"]
            # filter attention leaves only the dirty project
            app.action_cycle_lobby_filter()  # all -> attention
            await settle(pilot)
            assert table.row_count == 1
            assert table.ordered_rows[0].key.value == ids["zebra"]
            assert app._lobby_filter == "attention"
            # cycling again returns to all projects
            app.action_cycle_lobby_filter()
            await settle(pilot)
            assert table.row_count == 3
            # sort/filter keys are lobby-only in the footer
            assert app.check_action("cycle_lobby_sort", ()) is True
            app._handle_project_pick(alpha)
            await settle(pilot)
            assert app.check_action("cycle_lobby_sort", ()) is False

    asyncio.run(exercise())


def test_lobby_pick_up_where_you_left_off(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "resume-me")
    registry_module.ProjectRegistry().register(repository)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            store = JournalStore(app.registry.db_path, source="human:tui")
            store.add_note(project, "Chose SQLite", "Local-first, no server.")
            store.add_task(project, "Wire up the picker")
            await pilot.press("escape")
            await settle(pilot)
            assert app.current_view == "home"
            text = app._home().plain
            assert "PICK UP WHERE YOU LEFT OFF" in text
            assert "resume-me" in text
            assert "note 'Chose SQLite'" in text
            assert "1 open task" in text
            assert "last seen" in text

    asyncio.run(exercise())


def test_lobby_state_cache_skips_fresh_entries(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.services.registry as registry_module

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "cached-project")
    registry_module.ProjectRegistry().register(repository)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            await settle(pilot)
            await app.workers.wait_for_complete()
            await settle(pilot)
            project = app.registry.list_projects()[0]
            assert project.id in app._states
            assert project.id in app._state_loaded_at
            # a second non-forced load finds nothing stale and spawns no worker
            before = len(app.workers)
            app._start_state_load(app.registry.list_projects())
            assert len(app.workers) == before
            # r forces a fresh check even inside the TTL
            app.action_refresh_view()
            await app.workers.wait_for_complete()
            await settle(pilot)
            assert project.id in app._states

    asyncio.run(exercise())


def test_focus_key_starts_and_ends_a_session(tmp_path: Path, monkeypatch) -> None:
    from breezy_trace.services.focus import active_focus, list_focus

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "focus-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)

            await pilot.press("f")
            await settle(pilot)
            form = app.screen
            assert isinstance(form, FormScreen)
            form.query_one("#field-intent", Input).value = "polish the parser"
            form._save()
            await settle(pilot)

            row = active_focus(app.registry.db_path)
            assert row is not None
            assert row["intent"] == "polish the parser"
            assert row["project_id"] == app.active_project.id
            # The open session is announced on the project page.
            assert "In focus" in app._parts["overview"][1].plain

            # f again ends it — no form this time.
            await pilot.press("f")
            await settle(pilot)
            assert active_focus(app.registry.db_path) is None
            sessions = list_focus(app.active_project.id, db_path=app.registry.db_path)
            assert len(sessions) == 1 and sessions[0]["ended_at_utc"] is not None

    asyncio.run(exercise())


def test_focus_key_outside_a_project_explains_itself(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            await settle(pilot)
            await pilot.press("f")
            await settle(pilot)
            assert app.current_view == "home"
            assert "focus session" in app._home().plain.lower() or app.screen is app._main

    asyncio.run(exercise())


def test_weekly_review_view_shows_retrospective(tmp_path: Path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "review-project", commit=True)
    subprocess.run(
        ["git", "-C", str(repository), "config", "user.email", "t@e.com"],
        check=True,
        capture_output=True,
        text=True,
    )

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            store = JournalStore(app.registry.db_path)
            store.add_task(app.active_project, "Carry this over", priority="high")
            await pilot.press("u")
            assert app.current_view == "standup"
            assert app._review_mode is False
            app.action_weekly_review()
            await settle(pilot)
            text = app._standup_text().plain
            assert "Weekly review" in text and "last 7 days" in text
            assert "review-project" in text
            assert "Carry this over" in text and "high priority" in text
            await pilot.press("u")
            assert app._review_mode is False
            assert "last 24 hours" in app._standup_text().plain

    asyncio.run(exercise())


def test_delete_timeline_event_flow(tmp_path: Path, monkeypatch) -> None:
    from breezy_trace.core.events import list_events
    from breezy_trace.ui.screens.dialogs import ConfirmScreen

    _isolate(tmp_path, monkeypatch)
    repository = _init_repo(tmp_path / "timeline-project")

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(120, 36)) as pilot:
            app = pilot.app
            app._handle_project_pick(repository)
            await settle(pilot)
            project = app.active_project
            JournalStore(app.registry.db_path).add_note(project, "Doomed note")
            event_id = next(
                row["id"]
                for row in list_events(project_id=project.id, db_path=app.registry.db_path)
                if row["kind"] == "note"
            )

            app.action_delete_event()
            await settle(pilot)
            assert isinstance(app.screen, ChoiceScreen)
            app.screen.dismiss(event_id)
            await settle(pilot)
            assert isinstance(app.screen, ConfirmScreen)
            app.screen.dismiss(False)
            await settle(pilot)
            visible = list_events(project_id=project.id, db_path=app.registry.db_path)
            assert any(row["id"] == event_id for row in visible)

            app.action_delete_event()
            await settle(pilot)
            app.screen.dismiss(event_id)
            await settle(pilot)
            app.screen.dismiss(True)
            await settle(pilot)
            visible = list_events(project_id=project.id, db_path=app.registry.db_path)
            assert all(row["id"] != event_id for row in visible)
            deleted = list_events(
                project_id=project.id,
                include_deleted=True,
                db_path=app.registry.db_path,
            )
            row = next(r for r in deleted if r["id"] == event_id)
            assert row["deleted_at"]

    asyncio.run(exercise())
