"""Every key, dialog flow and background job the app can run (TraceActions mixin).

These methods used to live on ``TraceApp`` itself; they are unchanged and still
reach every other part of the app through ``self``.
"""

import inspect
import sqlite3
import subprocess
import tempfile
import time
import webbrowser
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from breezy_trace.ui.app import TraceApp

from textual.app import SystemCommand
from textual.screen import Screen
from textual.widgets import DataTable
from textual.widgets.data_table import RowDoesNotExist

from breezy_trace.core.config import data_dir
from breezy_trace.core.events import list_events, soft_delete_event
from breezy_trace.core.lobby import FILTERS, SORT_ORDERS, cycle_order
from breezy_trace.core.models import Project
from breezy_trace.core.time import format_when
from breezy_trace.services import actions, launchers
from breezy_trace.services.demo import ensure_demo
from breezy_trace.services.editor import NOTE_TEMPLATE, edit_text, parse_note_text
from breezy_trace.services.focus import (
    active_focus,
    end_focus,
    link_session_commits,
    start_focus,
)
from breezy_trace.services.git import commits_between, hooks_dir
from breezy_trace.services.hooks import install_hooks, uninstall_hooks
from breezy_trace.services.journal import JournalStore, parse_search_filter
from breezy_trace.services.registry import ProjectError
from breezy_trace.services.remotes import list_remotes, primary_remote
from breezy_trace.services.runners import detect_commands, resolve_executable
from breezy_trace.services.secrets import find_secrets
from breezy_trace.services.settings import load_settings, save_setting
from breezy_trace.services.testrunner import junit_counts
from breezy_trace.services.testruns import TestRunStore
from breezy_trace.services.visits import begin_visit, end_visit
from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui import keymap as ui_keymap
from breezy_trace.ui.keymap import LOBBY_VIEWS, PROJECT_KEY_HINTS, PROJECT_VIEWS
from breezy_trace.ui.screens.connect import ConnectScreen
from breezy_trace.ui.screens.dialogs import (
    ChoiceScreen,
    ConfirmScreen,
    FormScreen,
    HelpScreen,
)
from breezy_trace.ui.screens.doctor import DoctorScreen
from breezy_trace.ui.screens.features import FeaturesScreen
from breezy_trace.ui.screens.intro import IntroScreen
from breezy_trace.ui.screens.map import MapScreen
from breezy_trace.ui.screens.tour import TourScreen
from breezy_trace.ui.text import _clean
from breezy_trace.ui.theme import (
    apply_theme,
    current_theme,
    next_theme,
    theme_label,
)
from breezy_trace.ui.widgets import ProjectPicker


@dataclass(frozen=True, slots=True)
class PaletteAction:
    """One Breezy Trace command as it appears in the Ctrl+P palette."""

    title: str
    help: str
    action: str
    params: tuple[object, ...] = ()


# Commands offered by the command palette come from ui.keymap.COMMANDS.


class TraceActions:
    """App commands: navigation, dialogs, journal writes and one-shot jobs."""

    def action_take_tour(self) -> None:
        """Replay the first-run tour; finishing or skipping marks it seen."""
        if self.screen is not self._main:
            return
        self.push_screen(TourScreen(), lambda _result: save_setting("tour_done", "on"))

    def _maybe_offer_tour(self) -> None:
        """Show the welcome tour once, on a first-ever lobby with no projects."""
        if self.screen is not self._main:
            return
        if load_settings().get("tour_done"):
            return
        if self.active_project is not None or self.registry.list_projects():
            return
        self.action_take_tour()

    def action_show_features(self) -> None:
        """Open the feature browser: every capability, keyed or not."""
        if self.screen is not self._main:
            return
        self.push_screen(FeaturesScreen())

    def action_connect_ai(self) -> None:
        """Open the AI-assistant connect screen."""
        if self.screen is not self._main:
            return
        self.push_screen(ConnectScreen())

    def action_run_doctor(self) -> None:
        """Open the health-check screen; checks run off the UI thread."""
        if self.screen is not self._main:
            return
        self.push_screen(DoctorScreen())

    def action_dismiss_checklist(self) -> None:
        """Hide the lobby get-started checklist (palette: lobby scope only)."""
        if self.screen is not self._main or self.current_view != "home":
            return
        save_setting("checklist_dismissed", "on")
        self._render_view("home")
        self.notify("Get-started list hidden.", title="Lobby")

    def action_cycle_theme(self) -> None:
        if self.screen is not self._main:
            return
        name = apply_theme(next_theme(current_theme()))
        save_setting("theme", name)
        self._sync_builtin_theme()
        with suppress(Exception):  # restyling is cosmetic; never fail the key press
            self.refresh_css()
        for project_id, status in list(self._states.items()):
            self._record_state(project_id, status)
        self._render_view(self.current_view)
        self.notify(theme_label(name), title="Theme")

    # ------------------------------------------------------------- interaction

    def _handle_project_pick(self, selected_path: Path | None) -> None:
        if selected_path is None:
            return
        try:
            project = self.registry.find_by_path(selected_path)
            if project is None:
                project = self.registry.register(selected_path)
                self._boot_ids.append(project.id)
                self._add_project_row(project)
                self._start_state_load([project])
        except (OSError, ProjectError, ValueError) as error:
            if (
                isinstance(error, ProjectError)
                and str(error).startswith("Not inside a Git repository")
                and selected_path.is_dir()
            ):
                self._offer_git_init(selected_path)
                return
            self.notify(str(error), title=ui_copy.COULD_NOT_OPEN_PROJECT, severity="error")
            return
        self._activate_project(project)

    def _offer_git_init(self, folder: Path) -> None:
        self.push_screen(
            ConfirmScreen(
                ui_copy.NOT_GIT_TITLE,
                [
                    str(folder),
                    "",
                    *ui_copy.NOT_GIT_LINES,
                ],
                ui_copy.CREATE_REPOSITORY,
            ),
            lambda confirmed: self._init_folder(folder, bool(confirmed)),
        )

    def _init_folder(self, folder: Path, confirmed: bool) -> None:
        if not confirmed:
            return
        try:
            project = actions.adopt_folder(self.registry, folder)
        except (ProjectError, OSError) as error:
            self.notify(str(error), title=ui_copy.COULD_NOT_ADD_FOLDER, severity="error")
            return
        self._adopt_project(project)
        self.notify(ui_copy.ADDED_PROJECT.format(name=project.name))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None and event.row_key.value is not None:
            self._highlighted = str(event.row_key.value)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.row_key is None:
            return
        project_id = str(event.row_key.value)
        project = next(
            (item for item in self.registry.list_projects() if item.id == project_id), None
        )
        if project is not None:
            self._activate_project(project)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Show only the keys that make sense here.

        Every command's active views live in ``ui.keymap.COMMANDS``; this
        resolves them per action, with two hand-kept exceptions: ``need_project``
        stubs explain themselves outside a project, and ``goto('home')`` is the
        way back so it hides on the lobby itself.
        """
        if action == "need_project":
            key = parameters[0] if parameters else ""
            if self.current_view in PROJECT_VIEWS:
                return False
            return not (key == "n" and self.current_view == "home")  # n = new project here
        if action == "goto" and parameters == ("home",):
            return self.current_view != "home"
        views = ui_keymap.action_views(action)
        return True if views is None else self.current_view in views

    def _exit_note_due(self) -> bool:
        project = self.active_project
        if project is None or self._project_opened_at is None or self.current_view == "home":
            return False
        if self._exit_note_asked or self._note_added_this_session:
            return False
        if load_settings().get("exit_note", "on") == "off":
            return False
        return (self._now() - self._project_opened_at).total_seconds() >= 120

    def _offer_exit_note(self, on_done: Callable[[], None]) -> bool:
        if not self._exit_note_due():
            return False
        project = self.active_project
        assert project is not None
        self._exit_note_asked = True
        self.push_screen(
            FormScreen(
                ui_copy.EXIT_NOTE_TITLE,
                [("text", ui_copy.EXIT_NOTE_FIELD, "")],
                hint=ui_copy.EXIT_NOTE_HINT,
                required=(),
            ),
            lambda values: self._handle_exit_note(values, project, on_done),
        )
        return True

    async def action_quit(self) -> None:
        if self._offer_exit_note(self._leave_app):
            return
        self._leave_app()

    def _handle_exit_note(
        self, values: dict[str, str] | None, project: Project, on_done: Callable[[], None]
    ) -> None:
        text = (values or {}).get("text", "").strip()
        if text:
            self._note_added_this_session = True
            try:
                JournalStore(self.registry.db_path, source="human:tui").add_note(
                    project, "Next time", text
                )
            except (ValueError, RuntimeError):
                self.notify(ui_copy.NOTE_NOT_SAVED, severity="warning")
        on_done()

    def _activate_project(self, project: Project) -> None:
        self.unregistered_root = None
        self.active_project = project
        self._project_opened_at = self._now()
        self._note_added_this_session = False
        self._exit_note_asked = False
        self.registry.mark_opened(project.id)
        self._render_view("overview")

    def _ensure_visit(self, project: Project) -> None:
        """Keep a visit row open exactly while a project page is on screen."""
        if self._active_visit_project == project.id:
            return
        self._close_active_visit()
        try:
            begin_visit(project.id, self._now(), db_path=self.registry.db_path, source="human:tui")
        except (OSError, sqlite3.Error):
            self.notify(ui_copy.VISIT_NOT_RECORDED, severity="warning")
        self._active_visit_project = project.id

    def _close_active_visit(self) -> None:
        project_id = self._active_visit_project
        self._active_visit_project = None
        if project_id is None:
            return
        # An unrecorded end is repaired by the next begin_visit.
        with suppress(Exception):
            end_visit(project_id, self._now(), db_path=self.registry.db_path, source="human:tui")

    def _leave_app(self) -> None:
        self._close_active_visit()
        self.exit()

    def _open_project_by_id(self, project_id: str) -> None:
        if self.screen is not self._main:
            return
        project = next(
            (item for item in self.registry.list_projects() if item.id == project_id), None
        )
        if project is None:
            self.notify(ui_copy.PROJECT_GONE, severity="warning")
            return
        self._activate_project(project)

    @staticmethod
    def _command_callback(app: "TraceApp", spec: PaletteAction) -> Callable[[], object]:
        async def callback() -> None:
            if spec.action == "goto":
                app.action_goto(str(spec.params[0]))
            elif spec.action == "_open_project_by_id":
                app._open_project_by_id(str(spec.params[0]))
            else:
                # Palette scope already decided this command belongs here, so
                # dispatch directly instead of run_action (which would re-apply
                # the key's narrower check_action view set).
                method = getattr(app, f"action_{spec.action}", None)
                if method is None:
                    return
                result = method(*spec.params)
                if inspect.isawaitable(result):
                    await result

        return callback

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        """Breezy Trace actions for the Textual command palette.

        Textual's own Theme and screenshot commands are replaced with the
        application's actions. The lobby gets project jumps; a project page gets
        project actions. Quit is available everywhere.
        """
        del screen  # The available actions depend on the app view, not the palette screen.
        lobby = self.current_view in LOBBY_VIEWS or self.active_project is None
        scope = "lobby" if lobby else "project"
        for command in ui_keymap.palette_commands(scope):
            spec = PaletteAction(
                command.palette_title or command.label,
                command.palette_help or command.help,
                command.action,
                command.params,
            )
            yield SystemCommand(spec.title, spec.help, self._command_callback(self, spec))
        if lobby:
            for project in self.registry.list_projects():
                spec = PaletteAction(
                    f"Go to {project.name}",
                    f"Open {project.name}'s project page.",
                    "_open_project_by_id",
                    (project.id,),
                )
                yield SystemCommand(spec.title, spec.help, self._command_callback(self, spec))

    def action_goto(self, view: str) -> None:
        if self.screen is not self._main:
            return
        if view != "home" and self.active_project is None:
            self.notify(
                ui_copy.NO_PROJECT,
                title="No project open",
            )
            return
        if view == "map":
            # The map is a full-screen destination, not a panel view: the tab
            # and its number key launch it like the M shortcut does.
            self.action_project_map()
            return
        if (
            view == "home"
            and self.current_view != "home"
            and self._offer_exit_note(lambda: self._render_view("home"))
        ):
            return
        self._render_view(view)

    def action_open_project(self) -> None:
        if self.screen is not self._main:
            return
        self.push_screen(ProjectPicker(self.unregistered_root), self._handle_project_pick)

    def action_cycle_lobby_sort(self) -> None:
        """Cycle the lobby project order: recent, name, attention (S)."""
        if self.screen is not self._main or self.current_view != "home":
            return
        self._lobby_sort = cycle_order(self._lobby_sort, SORT_ORDERS)
        self._render_view("home")
        self.notify(f"Projects sorted by {self._lobby_sort}.", title="Lobby")

    def action_cycle_lobby_filter(self) -> None:
        """Cycle the lobby project filter: all, needs attention (F)."""
        if self.screen is not self._main or self.current_view != "home":
            return
        self._lobby_filter = cycle_order(self._lobby_filter, FILTERS)
        self._render_view("home")
        self.notify(
            "Showing every project."
            if self._lobby_filter == "all"
            else "Showing projects that need attention.",
            title="Lobby",
        )

    def action_toggle_exit_note(self) -> None:
        if self.current_view != "settings":
            self.notify("Open Settings with 7 to change the exit note.", severity="warning")
            return
        current = load_settings().get("exit_note", "on")
        save_setting("exit_note", "off" if current != "off" else "on")
        self.action_refresh_view()

    def action_show_help(self) -> None:
        if isinstance(self.screen, HelpScreen):
            self.screen.dismiss(None)
            return
        if isinstance(self.screen, IntroScreen):
            return
        self.push_screen(HelpScreen())

    def action_refresh_view(self) -> None:
        if self.screen is not self._main:
            return
        if self.current_view == "home":
            self._start_state_load(self.registry.list_projects(), force=True)
        elif self.current_view == "metrics" and self.active_project is not None:
            self._metrics.pop(self.active_project.id, None)
        self._render_view(self.current_view)
        self.notify(ui_copy.REFRESHED)

    # --------------------------------------------------------- manual features

    def _project_for_action(self) -> Project | None:
        if self.screen is not self._main or self.current_view == "home":
            return None
        return self.active_project

    def _journal_call(self, message: str, operation, *secret_parts: str) -> None:
        try:
            operation(JournalStore(self.registry.db_path, source="human:tui"))
        except (ValueError, RuntimeError) as error:
            self.notify(str(error), title="Not saved", severity="error")
            return
        self.notify(message)
        kinds = find_secrets(" ".join(part for part in secret_parts if part))
        if kinds:
            self.notify(
                ui_copy.SECRET_WARNING.format(kinds=", ".join(kinds)),
                title="Credential-looking text",
                severity="warning",
            )
        self._render_view(self.current_view)

    def action_new_note(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        self.push_screen(
            FormScreen(
                ui_copy.NEW_NOTE_TITLE,
                list(ui_copy.NEW_NOTE_FIELDS),
                hint=ui_copy.NEW_NOTE_HINT,
            ),
            lambda values: self._save_note(project, values),
        )

    def _save_note(self, project: Project, values: dict[str, str] | None) -> None:
        if values:
            self._note_added_this_session = True
            self._journal_call(
                ui_copy.NOTE_SAVED,
                lambda store: store.add_note(project, values["title"], values.get("body", "")),
                values["title"],
                values.get("body", ""),
            )

    def action_pin_note(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        notes = JournalStore(self.registry.db_path).list_entries(project, limit=30)
        if not notes:
            self.notify(ui_copy.NO_NOTES_TO_EDIT)
            return
        rows = {row["id"]: row for row in notes}
        self.push_screen(
            ChoiceScreen(
                ui_copy.PIN_PICK_TITLE,
                [
                    (
                        row["id"],
                        ("[pinned] " if row["pinned"] else "") + _clean(row["title"]),
                    )
                    for row in notes
                ],
            ),
            lambda entry_id: self._toggle_pin(project, rows.get(entry_id)),
        )

    def _toggle_pin(self, project: Project, row) -> None:
        if row is None:
            return
        pinned = not row["pinned"]
        try:
            JournalStore(self.registry.db_path, source="human:tui").set_note_pinned(
                project, row["id"], pinned
            )
        except (OSError, sqlite3.Error, ValueError) as error:
            self.notify(str(error) or ui_copy.NOT_SAVED, severity="error")
            return
        self.notify(ui_copy.NOTE_PINNED if pinned else ui_copy.NOTE_UNPINNED)
        self._render_view(self.current_view)

    def action_edit_note(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        notes = JournalStore(self.registry.db_path).list_entries(project, limit=30)
        if not notes:
            self.notify(ui_copy.NO_NOTES_TO_EDIT)
            return
        rows = {row["id"]: row for row in notes}
        self.push_screen(
            ChoiceScreen(
                ui_copy.EDIT_PICK_TITLE,
                [(row["id"], _clean(row["title"])) for row in notes],
            ),
            lambda entry_id: self._edit_note_form(project, rows.get(entry_id)),
        )

    def _edit_note_form(self, project: Project, row) -> None:
        if row is None:
            return
        entry_id = row["id"]
        self.push_screen(
            FormScreen(
                ui_copy.EDIT_PICK_TITLE,
                list(ui_copy.NEW_NOTE_FIELDS),
                defaults={"title": row["title"], "body": row["body"]},
            ),
            lambda values: self._update_note(project, entry_id, values),
        )

    def _update_note(self, project: Project, entry_id: str, values: dict[str, str] | None) -> None:
        if values:
            self._journal_call(
                ui_copy.NOTE_UPDATED,
                lambda store: store.update_note(
                    project, entry_id, title=values["title"], body=values.get("body", "")
                ),
                values["title"],
                values.get("body", ""),
            )

    def action_new_task(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        self.push_screen(
            FormScreen(
                ui_copy.NEW_TASK_TITLE,
                list(ui_copy.NEW_TASK_FIELDS),
            ),
            lambda values: self._save_task(project, values),
        )

    def _save_task(self, project: Project, values: dict[str, str] | None) -> None:
        if values:
            self._journal_call(
                ui_copy.TASK_ADDED,
                lambda store: store.add_task(
                    project,
                    values["title"],
                    values.get("details", ""),
                    priority=values.get("priority", "") or "normal",
                    due=values.get("due") or None,
                ),
                values["title"],
                values.get("details", ""),
            )

    def action_new_decision(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        self.push_screen(
            FormScreen(
                ui_copy.NEW_DECISION_TITLE,
                list(ui_copy.NEW_DECISION_FIELDS),
                hint=ui_copy.NEW_DECISION_HINT,
                required=("title", "decision"),
            ),
            lambda values: self._save_decision(project, values),
        )

    def _save_decision(self, project: Project, values: dict[str, str] | None) -> None:
        if not values:
            return
        self._journal_call(
            ui_copy.DECISION_RECORDED,
            lambda store: store.add_decision(
                project, values["title"], values["decision"], values.get("context", "")
            ),
            values["title"],
            values["decision"],
            values.get("context", ""),
        )

    def action_supersede_decision(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        active = JournalStore(self.registry.db_path).list_decisions(project, status="active")
        if len(active) < 2:
            self.notify(ui_copy.NEED_TWO_ACTIVE_DECISIONS)
            return
        self.push_screen(
            ChoiceScreen(
                ui_copy.SUPERSEDE_PICK_TITLE,
                [(row["id"], _clean(row["title"])) for row in active],
            ),
            lambda decision_id: self._pick_superseding(project, decision_id),
        )

    def _pick_superseding(self, project: Project, old_id: str | None) -> None:
        if old_id is None:
            return
        replacements = [
            row
            for row in JournalStore(self.registry.db_path).list_decisions(project, status="active")
            if row["id"] != old_id
        ]
        self.push_screen(
            ChoiceScreen(
                ui_copy.SUPERSEDE_BY_TITLE,
                [(row["id"], _clean(row["title"])) for row in replacements],
            ),
            lambda new_id: self._supersede(project, old_id, new_id),
        )

    def _supersede(self, project: Project, old_id: str, new_id: str | None) -> None:
        if new_id is None:
            return
        try:
            done = JournalStore(self.registry.db_path, source="human:tui").supersede_decision(
                project, old_id, new_id
            )
        except (OSError, sqlite3.Error) as error:
            self.notify(str(error) or ui_copy.NOT_SAVED, severity="error")
            return
        if done:
            self.notify(ui_copy.DECISION_SUPERSEDED)
            self._render_view(self.current_view)
        else:
            self.notify(ui_copy.NOT_SAVED, severity="warning")

    def action_reinstate_decision(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        superseded = JournalStore(self.registry.db_path).list_decisions(
            project, status="superseded"
        )
        if not superseded:
            self.notify(ui_copy.NO_SUPERSEDED_DECISIONS)
            return
        self.push_screen(
            ChoiceScreen(
                ui_copy.REINSTATE_PICK_TITLE,
                [(row["id"], _clean(row["title"])) for row in superseded],
            ),
            lambda decision_id: self._reinstate(project, decision_id),
        )

    def _reinstate(self, project: Project, decision_id: str | None) -> None:
        if decision_id is None:
            return
        try:
            done = JournalStore(self.registry.db_path, source="human:tui").reinstate_decision(
                project, decision_id
            )
        except (OSError, sqlite3.Error) as error:
            self.notify(str(error) or ui_copy.NOT_SAVED, severity="error")
            return
        if done:
            self.notify(ui_copy.DECISION_REINSTATED)
            self._render_view(self.current_view)
        else:
            self.notify(ui_copy.NOT_SAVED, severity="warning")

    def action_delete_event(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        events = list_events(project.id, limit=30, db_path=self.registry.db_path)
        if not events:
            self.notify(ui_copy.NO_EVENTS_TO_DELETE)
            return
        self.push_screen(
            ChoiceScreen(
                ui_copy.DELETE_EVENT_PICK_TITLE,
                [
                    (
                        row["id"],
                        f"{format_when(row['ts_utc'], self._now())} · "
                        f"{row['kind']} · {_clean(row['title'])}",
                    )
                    for row in events
                ],
            ),
            lambda event_id: self._confirm_delete_event(project, event_id),
        )

    def _confirm_delete_event(self, project: Project, event_id: str | None) -> None:
        if event_id is None:
            return
        self.push_screen(
            ConfirmScreen(
                ui_copy.DELETE_EVENT_PICK_TITLE,
                [ui_copy.DELETE_EVENT_CONFIRM],
                "Delete event",
            ),
            lambda confirmed: self._delete_event(project, event_id, bool(confirmed)),
        )

    def _delete_event(self, project: Project, event_id: str, confirmed: bool) -> None:
        if not confirmed:
            return
        if soft_delete_event(event_id, db_path=self.registry.db_path):
            self.notify(ui_copy.EVENT_DELETED)
            self._render_view(self.current_view)
        else:
            self.notify(ui_copy.NOT_SAVED, severity="warning")

    def action_complete_task(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        open_tasks = JournalStore(self.registry.db_path).list_tasks(project, "open")
        if not open_tasks:
            self.notify(ui_copy.NO_OPEN_TASKS)
            return
        self.push_screen(
            ChoiceScreen(
                ui_copy.COMPLETE_TASK_TITLE,
                [(row["id"], _clean(row["title"])) for row in open_tasks],
            ),
            lambda task_id: self._complete_task(project, task_id),
        )

    def _complete_task(self, project: Project, task_id: str | None) -> None:
        if task_id:
            self._journal_call(
                ui_copy.TASK_COMPLETED, lambda store: store.complete_task(project, task_id)
            )

    def action_reopen_task(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        done_tasks = JournalStore(self.registry.db_path).list_tasks(project, "done")
        if not done_tasks:
            self.notify(ui_copy.NO_DONE_TASKS)
            return
        self.push_screen(
            ChoiceScreen(
                ui_copy.REOPEN_TASK_TITLE,
                [(row["id"], _clean(row["title"])) for row in done_tasks],
            ),
            lambda task_id: self._reopen_task(project, task_id),
        )

    def _reopen_task(self, project: Project, task_id: str | None) -> None:
        if task_id:
            self._journal_call(
                ui_copy.TASK_REOPENED, lambda store: store.reopen_task(project, task_id)
            )

    def action_focus_session(self) -> None:
        """Toggle a focus session: end the open one, or ask what you're on."""
        if self.screen is not self._main:
            return
        try:
            open_row = active_focus(self.registry.db_path)
        except (OSError, sqlite3.Error):
            self.notify(ui_copy.FOCUS_NOT_RECORDED, severity="warning")
            return
        if open_row is not None:
            self._end_focus(open_row)
            return
        project = self._project_for_action()
        if project is None:
            return
        self.push_screen(
            FormScreen(
                ui_copy.FOCUS_TITLE,
                list(ui_copy.FOCUS_FIELDS),
                hint=ui_copy.FOCUS_HINT,
                required=(),
            ),
            lambda values: self._start_focus(project, values),
        )

    def _start_focus(self, project: Project, values: dict[str, str] | None) -> None:
        if values is None:
            return
        try:
            start_focus(
                project.id,
                intent=values.get("intent", ""),
                db_path=self.registry.db_path,
                source="human:tui",
            )
        except (OSError, sqlite3.Error, ValueError) as error:
            self.notify(str(error) or ui_copy.FOCUS_NOT_RECORDED, severity="error")
            return
        self.notify(ui_copy.FOCUS_STARTED)
        self._render_view(self.current_view)

    def _end_focus(self, row) -> None:
        try:
            session_id = end_focus(row["id"], db_path=self.registry.db_path, source="human:tui")
        except (OSError, sqlite3.Error) as error:
            self.notify(str(error) or ui_copy.FOCUS_NOT_RECORDED, severity="error")
            return
        linked = 0
        if session_id is not None:
            with suppress(Exception):  # linking is best-effort; never fail the key press
                linked = link_session_commits(
                    session_id, commits_between, db_path=self.registry.db_path
                )
        message = ui_copy.FOCUS_ENDED
        if linked:
            noun = "commit" if linked == 1 else "commits"
            message += f" Linked {linked} {noun}."
        self.notify(message)
        self._render_view(self.current_view)

    def _start_job(self, label: str, work) -> None:
        self.notify(ui_copy.JOB_IN_PROGRESS.format(label=label), title=ui_copy.WORKING)
        self.run_worker(
            lambda: self._run_job(label, work),
            thread=True,
            group="jobs",
            exit_on_error=False,
        )

    def _run_job(self, label: str, work) -> None:
        try:
            message, failed = work(), False
        except Exception as error:  # noqa: BLE001
            message, failed = str(error) or error.__class__.__name__, True
        try:
            self.call_from_thread(self._job_done, label, message, failed)
        except Exception:  # noqa: BLE001
            return

    def _job_done(self, label: str, message: str, failed: bool) -> None:
        self.notify(
            message,
            title=ui_copy.JOB_FAILED.format(label=label) if failed else label,
            severity="error" if failed else "information",
            timeout=8,
        )
        if self.screen is self._main and self.current_view != "home":
            self._render_view(self.current_view)

    def action_project_map(self) -> None:
        project = self._project_for_action()
        if project is None:
            return
        if project.is_remote:
            self.notify(
                "Remote-only projects have no local source to map. "
                "Clone the repository first (ADR-010).",
                severity="warning",
            )
            return
        self.push_screen(MapScreen(project, self.registry.db_path))

    def action_index_code(self) -> None:
        project = self._project_for_action()
        if project is not None:
            self._start_job(
                "Indexing code", lambda: actions.index_code(self.registry.db_path, project)
            )

    def action_scan_activity(self) -> None:
        project = self._project_for_action()
        if project is not None:
            self._start_job(
                "Scanning activity", lambda: actions.scan_activity(self.registry.db_path, project)
            )

    def action_sync_sessions(self) -> None:
        project = self._project_for_action()
        if project is not None:
            self._start_job(
                "Syncing sessions", lambda: actions.sync_sessions(self.registry.db_path, project)
            )

    def action_backup_data(self) -> None:
        if self.screen is not self._main:
            return
        self._start_job(
            "Backing up",
            lambda: f"Backup created: {actions.backup_now(self.registry.db_path, data_dir())}",
        )

    def _log_export(self, project: Project, path: Path, name: str) -> None:
        """ADR-015: measure the exported payload for the savings dashboard."""
        try:
            from breezy_trace.services import usage as usage_svc

            usage_svc.record_usage(
                self.registry.db_path,
                project=project,
                session=self._usage_session,
                source="human:tui",
                channel="tui",
                name=name,
                payload_text=path.read_text(encoding="utf-8", errors="replace"),
            )
        except Exception:  # noqa: BLE001 - logging must never break the export
            return

    def action_export_handoff(self) -> None:
        project = self._project_for_action()
        if project is not None:

            def work() -> str:
                target = actions.export_handoff(
                    self.registry.db_path, project, data_dir() / "handoffs"
                )
                self._log_export(project, target, "handoff")
                return f"Handoff written: {target}"

            self._start_job("Writing handoff", work)

    def action_export_context(self) -> None:
        project = self._project_for_action()
        if project is not None:

            def work() -> str:
                target = actions.export_context(
                    self.registry.db_path, project, data_dir() / "context"
                )
                self._log_export(project, target, "context")
                return f"Context file written: {target}"

            self._start_job("Writing context file", work)

    def _set_hooks(self, install: bool) -> None:
        project = self._project_for_action()
        if project is None:
            return
        hooks_path = hooks_dir(Path(project.path))
        if hooks_path is None:
            self.notify(ui_copy.HOOKS_NOT_A_REPO, severity="warning")
            return
        try:
            if install:
                results = install_hooks(hooks_path)
                if any(state != "foreign" for state in results.values()):
                    self.notify(ui_copy.HOOKS_INSTALLED)
                else:
                    self.notify(ui_copy.HOOKS_ALREADY_INSTALLED)
            else:
                removed = uninstall_hooks(hooks_path)
                self.notify(ui_copy.HOOKS_REMOVED if removed else ui_copy.HOOKS_NONE_INSTALLED)
        except OSError as error:
            self.notify(str(error) or "Git hooks failed", severity="error")

    def action_install_hooks(self) -> None:
        self._set_hooks(install=True)

    def action_uninstall_hooks(self) -> None:
        self._set_hooks(install=False)

    def action_import_todos(self) -> None:
        project = self._project_for_action()
        if project is not None:
            self._start_job(
                "Importing TODOs",
                lambda: actions.import_todos(self.registry.db_path, project, source="human:tui"),
            )

    def action_new_note_editor(self) -> None:
        """Write a note in $VISUAL / $EDITOR; the terminal UI pauses while it is open."""
        project = self._project_for_action()
        if project is None:
            return
        try:
            with self.suspend():
                text = edit_text(NOTE_TEMPLATE)
        except Exception as error:  # noqa: BLE001
            self.notify(str(error), title=ui_copy.COULD_NOT_OPEN_EDITOR, severity="error")
            return
        title, body = parse_note_text(text)
        if not title:
            self.notify(ui_copy.NOTE_CANCELLED)
            return
        self._note_added_this_session = True
        self._journal_call(ui_copy.NOTE_SAVED, lambda store: store.add_note(project, title, body))

    def action_import_todos_any(self) -> None:
        self.action_import_todos()

    def action_new_note_editor_any(self) -> None:
        self.action_new_note_editor()

    def action_index_code_any(self) -> None:
        self.action_index_code()

    def action_scan_activity_any(self) -> None:
        self.action_scan_activity()

    def action_sync_sessions_any(self) -> None:
        self.action_sync_sessions()

    def action_backup_data_any(self) -> None:
        self.action_backup_data()

    # ---------------------------------- projects: add, create, clone, remove, web

    def action_need_project(self, key: str) -> None:
        if self.screen is not self._main:
            return
        self.notify(
            f"Highlight a project and press Enter first. Then {key} will "
            f"{PROJECT_KEY_HINTS.get(key, 'work')}.",
            title="Not inside a project",
        )

    def _adopt_project(self, project: Project) -> None:
        """Show a just-registered project in the list and open it."""
        self._boot_ids.append(project.id)
        self._add_project_row(project)
        self._start_state_load([project])
        self._activate_project(project)

    def action_new_project(self) -> None:
        if self.screen is not self._main or self.current_view != "home":
            return
        self.push_screen(
            FormScreen(
                "NEW PROJECT",
                [
                    ("name", "Project name", "my-new-tool"),
                    ("parent", "Create it inside this folder", ""),
                ],
                hint="Makes a folder with an empty Git repository and adds it to Trace.",
                required=("name", "parent"),
                defaults={"parent": str(Path.cwd())},
            ),
            self._create_project,
        )

    def _create_project(self, values: dict[str, str] | None) -> None:
        if not values:
            return
        try:
            project = actions.create_project(
                self.registry, Path(actions.clean_path_text(values["parent"])), values["name"]
            )
        except (ProjectError, OSError) as error:
            self.notify(str(error), title="Could not create the project", severity="error")
            return
        self._adopt_project(project)
        self.notify(f'Created "{project.name}" and added it to Breezy Trace.')

    def action_clone_project(self) -> None:
        if self.screen is not self._main or self.current_view != "home":
            return
        self.push_screen(
            FormScreen(
                "CLONE A REPOSITORY",
                [
                    (
                        "url",
                        "Repository URL",
                        "https://github.com/owner/repo.git  or  git@gitlab.com:group/repo.git",
                    ),
                    ("parent", "Clone it inside this folder", ""),
                ],
                hint="Runs git clone, which uses the network because you asked. Credentials stay with Git.",
                required=("url", "parent"),
                defaults={"parent": str(Path.cwd())},
            ),
            self._start_clone,
        )

    def _start_clone(self, values: dict[str, str] | None) -> None:
        if not values:
            return
        self.notify("Cloning; this can take a while.", title="Clone started")
        url, parent = values["url"], Path(actions.clean_path_text(values["parent"]))
        self.run_worker(
            lambda: self._run_clone(url, parent), thread=True, group="clone", exit_on_error=False
        )

    def _run_clone(self, url: str, parent: Path) -> None:
        try:
            project, message = actions.clone_project(self.registry, url, parent), ""
        except (ProjectError, OSError) as error:
            project, message = None, str(error)
        try:
            self.call_from_thread(self._clone_done, project, message)
        except Exception:  # noqa: BLE001
            return

    def _clone_done(self, project: Project | None, message: str) -> None:
        if project is None:
            self.notify(message, title="Clone failed", severity="error", timeout=10)
            return
        if self.screen is self._main:
            self._adopt_project(project)
        self.notify(f'Cloned "{project.name}" and added it to Breezy Trace.')

    def action_demo_project(self) -> None:
        """Build (or reopen) the packaged demo project and open it."""
        if self.screen is not self._main or self.current_view != "home":
            return
        self.notify("Preparing the demo project…", title="Demo")
        self.run_worker(lambda: self._run_demo(), thread=True, group="demo", exit_on_error=False)

    def _run_demo(self) -> None:
        try:
            project = ensure_demo(self.registry)[0]
            message = ""
        except (ProjectError, OSError) as error:
            project, message = None, str(error)
        try:
            self.call_from_thread(self._demo_done, project, message)
        except Exception:  # noqa: BLE001
            return

    def _demo_done(self, project: Project | None, message: str) -> None:
        if project is None:
            self.notify(message, title="Could not build the demo", severity="error", timeout=10)
            return
        if self.screen is self._main:
            self._adopt_project(project)
        self.notify(f'Opened the demo project "{project.name}".')

    def _highlighted_project(self) -> Project | None:
        wanted = self._highlighted or (self._boot_ids[0] if self._boot_ids else None)
        return next((item for item in self.registry.list_projects() if item.id == wanted), None)

    def action_remove_project(self) -> None:
        """Forget a project in Trace. Its files and Git history are never touched."""
        if self.screen is not self._main or self.current_view != "home":
            return
        project = self._highlighted_project()
        if project is None:
            self.notify("Highlight a project in the list first.", title="Nothing to remove")
            return
        counts = JournalStore(self.registry.db_path).project_counts(project)
        recorded = (
            counts["notes"] + counts["open_tasks"] + counts["done_tasks"] + counts["decisions"]
        )
        lines = [
            f"{project.name}",
            f"{project.path}",
            "",
            "This removes the project from Breezy Trace and deletes what Trace recorded for it:",
            (
                f"  {counts['notes']} notes · {counts['open_tasks'] + counts['done_tasks']} tasks · "
                f"{counts['decisions']} decisions, plus its code index and activity."
            ),
            "",
            "Your files and Git history on disk are NOT touched.",
        ]
        if recorded:
            lines.append("Tip: cancel and press b to back up the database first.")
        self.push_screen(
            ConfirmScreen("REMOVE FROM BREEZY TRACE?", lines, "Remove from Trace"),
            lambda confirmed: self._remove_project(project, bool(confirmed)),
        )

    def _remove_project(self, project: Project, confirmed: bool) -> None:
        assert self._main is not None
        if not confirmed:
            return
        if not self.registry.unregister(project.path):
            self.notify("That project was already gone.", severity="warning")
        with suppress(RowDoesNotExist):
            self._main.query_one("#project-table", DataTable).remove_row(project.id)
        self._states.pop(project.id, None)
        self._history.pop(project.id, None)
        self._metrics.pop(project.id, None)
        self._boot_ids = [item for item in self._boot_ids if item != project.id]
        self._highlighted = None
        if self.active_project is not None and self.active_project.id == project.id:
            self.active_project = None
        self._render_view("home")
        self.notify(f'Removed "{project.name}" from Breezy Trace. Your files are untouched.')

    def action_open_web(self) -> None:
        """Open the project's GitHub / GitLab / ... page in your browser."""
        project = self._project_for_action()
        if project is None:
            return
        remote = primary_remote(list_remotes(Path(project.path)))
        if remote is None:
            self.notify(
                "This project has no Git remote, so it only exists on this machine.",
                title="Local only",
            )
            return
        webbrowser.open(remote.web_url)
        self.notify(f"{remote.host}/{remote.slug}", title="Opened in your browser")

    # --------------------------------------------- developer actions: open, run

    def action_open_in(self) -> None:
        """Open the project in your editor, file manager or terminal."""
        project = self._project_for_action()
        if project is None:
            return
        path = Path(project.path)
        options: list[tuple[str, str]] = []
        editor = launchers.editor_command()
        if editor:
            options.append(("editor", f"Editor  ({Path(editor[0]).stem})"))
        options.append(("folder", launchers.file_manager_name()))
        options.append(("terminal", "Terminal here"))
        remote = primary_remote(list_remotes(path))
        if remote is not None:
            options.append(("web", f"{remote.provider}: {remote.slug}  (browser)"))
        self.push_screen(
            ChoiceScreen("OPEN THIS PROJECT IN…", options),
            lambda choice: self._open_in(project, choice),
        )

    def _open_in(self, project: Project, choice: str | None) -> None:
        if choice is None:
            return
        if choice == "web":
            self.action_open_web()
            return
        try:
            message = launchers.open_target(choice, Path(project.path))
        except launchers.LaunchError as error:
            self.notify(str(error), title="Could not open", severity="error", timeout=10)
            return
        self.notify(message)

    def action_run_command(self) -> None:
        """Run one of the project's own commands (tests, build, lint, scripts)."""
        project = self._project_for_action()
        if project is None:
            return
        commands = detect_commands(Path(project.path))
        if not commands:
            self.notify(
                "Looked for pytest, npm scripts, cargo, go, gradle, make and dotnet files "
                "in the project folder.",
                title="Nothing to run here",
            )
            return
        self.push_screen(
            ChoiceScreen(
                f"RUN IN {project.name.upper()}",
                [
                    (str(index), f"{item.label:<20} {item.source}")
                    for index, item in enumerate(commands)
                ],
            ),
            lambda choice: self._run_chosen(project, commands, choice),
        )

    def _run_chosen(self, project: Project, commands: list, choice: str | None) -> None:
        if choice is None:
            return
        command = commands[int(choice)]
        argv = resolve_executable(command)
        if argv is None:
            self.notify(
                f"{command.args[0]} was not found on your PATH.",
                title="Cannot run",
                severity="error",
            )
            return
        is_pytest = command.label == "pytest"
        started = time.monotonic()
        code = -1
        counts: dict[str, int] = {}
        junit_note = ""
        try:
            with self.suspend():
                if is_pytest:
                    with tempfile.TemporaryDirectory(prefix="breezy-trace-test-") as tmp:
                        junit = Path(tmp) / "junit.xml"
                        run_argv = [*argv, "-q", f"--junitxml={junit}"]
                        print(f"\n$ {' '.join(run_argv)}\n  in {project.path}\n")
                        code = subprocess.run(run_argv, cwd=project.path, check=False).returncode
                        counts = junit_counts(junit) or {}
                else:
                    print(f"\n$ {command.display}\n  in {project.path}\n")
                    code = subprocess.run(argv, cwd=project.path, check=False).returncode
                seconds = time.monotonic() - started
                count_text = (
                    f" — {counts.get('passed', 0)} passed, "
                    f"{counts.get('failed', 0)} failed, "
                    f"{counts.get('skipped', 0)} skipped"
                    if counts
                    else ""
                )
                print(
                    f"\n{'Passed' if code == 0 else 'Failed'}: exit code {code} "
                    f"after {seconds:.1f}s{count_text}"
                )
                if is_pytest:
                    TestRunStore(self.registry.db_path).record(
                        project,
                        command=command.display,
                        exit_code=code,
                        duration_seconds=round(seconds, 3),
                        source="human:tui",
                        **counts,
                    )
                    junit_note = " Recorded in test history (breezy-trace test last)."
                input("Press Enter to return to Breezy Trace... ")
        except Exception as error:  # noqa: BLE001  suspending is not supported everywhere
            self.notify(str(error), title="Could not run the command", severity="error")
            return
        self.notify(
            f"{command.label}: exit code {code}{junit_note}",
            title="Finished",
            severity="information" if code == 0 else "error",
        )
        self._render_view(self.current_view)

    def action_open_in_any(self) -> None:
        self.action_open_in()

    def action_run_command_any(self) -> None:
        self.action_run_command()

    # ----------------------------------------------------------------- standup

    def action_standup(self) -> None:
        """Your commits, finished tasks and what is next, across every project."""
        if self.screen is not self._main:
            return
        self._review_mode = False
        windows = (1, 3, 7)
        if self.current_view == "standup":
            self._standup_days = windows[(windows.index(self._standup_days) + 1) % len(windows)]
        else:
            self._standup_days = 1
        self._render_async("standup", self._standup_text)

    def action_weekly_review(self) -> None:
        """The weekly retrospective: focus, decisions, shipped work, still open."""
        if self.screen is not self._main:
            return
        self._review_mode = True
        self._standup_days = 7
        self._render_async("standup", self._standup_text)

    def action_standup_any(self) -> None:
        self.action_standup()

    # ------------------------------------------------------------------ search

    def action_search(self) -> None:
        if self.screen is not self._main:
            return
        self.push_screen(
            FormScreen(
                "SEARCH EVERYTHING",
                [
                    ("query", "Search for", "text in any note, task or decision"),
                    (
                        "narrow",
                        "Narrow (optional)",
                        "kind:note|task|decision · project:name",
                    ),
                ],
                hint="Searches every project's journal, on this machine only.",
            ),
            self._run_search,
        )

    def _run_search(self, values: dict[str, str] | None) -> None:
        if not values:
            return
        query = values["query"]
        kinds, project = parse_search_filter(values.get("narrow", ""))
        rows = JournalStore(self.registry.db_path).search_all(
            query, limit=40, kinds=kinds, project=project
        )
        display = query
        if values.get("narrow", "").strip():
            display += f" · {values['narrow'].strip()}"
        self._last_search = (display, rows)
        self._render("search", self._search_text())
