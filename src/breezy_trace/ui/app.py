"""Textual terminal workspace for Breezy Trace.

Two levels: the *lobby* (every project, shared metrics and attention) and a full-width
*project page* (Resume, Metrics, Journal, Git, Activity, Code, Settings) opened by
selecting a project. Git is only ever read. Every manual feature the CLI offers is also
a visible key here, and ``?`` / ``F1`` open help from anywhere. No background watcher or
network call exists; background threads only run one-shot, read-only Git work.

``TraceApp`` itself is only the shell: layout, lifecycle and bindings. Everything else
lives in mixins — ``ui.actions`` for keys and jobs, ``ui.state`` for Git-state loading,
``ui.render`` for the view pipeline, and ``ui.screens.*`` for each screen body — so this
file stays small (ADR-001).
"""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Static

from breezy_trace.core.models import GitStatus, Project
from breezy_trace.services.metrics import RepoMetrics
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.services.settings import load_settings
from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.actions import TraceActions
from breezy_trace.ui.render import TraceRendering
from breezy_trace.ui.screens.activity import ActivityView
from breezy_trace.ui.screens.code import CodeView
from breezy_trace.ui.screens.git import GitView
from breezy_trace.ui.screens.home import LobbyView
from breezy_trace.ui.screens.intro import IntroScreen
from breezy_trace.ui.screens.journal import JournalView
from breezy_trace.ui.screens.metrics import MetricsView
from breezy_trace.ui.screens.overview import OverviewView
from breezy_trace.ui.screens.parts import ViewParts
from breezy_trace.ui.screens.search import SearchView
from breezy_trace.ui.screens.settings import SettingsView
from breezy_trace.ui.screens.standup import StandupView
from breezy_trace.ui.state import TraceState
from breezy_trace.ui.theme import (
    DEFAULT_THEME,
    PALETTE,
    apply_theme,
    css_variables,
    reduce_motion,
)
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import (
    LIST_WIDTH,
    NARROW_WIDTH,
    PROJECT_KEY_HINTS,
    TABS,
    WIDE_WIDTH,
)
from breezy_trace.ui.widgets import TabLabel

THEME_CSS = """
Screen { background: $tr-bg; color: $tr-text; }
#topbar { height: 1; padding: 0 1; background: $tr-surface; color: $tr-text; }
#tabs { height: 1; padding: 0 1; background: $tr-bg; }
TabLabel { width: auto; height: 1; padding: 0 2 0 0; color: $tr-muted; }
TabLabel:hover { color: $tr-text; }
TabLabel.active { color: $tr-text; text-style: bold underline; }
#workspace { layout: horizontal; height: 1fr; padding: 0 1; }
#project-list {
    width: 42; min-width: 30; height: 1fr; margin-right: 1;
    border: round $tr-border; background: $tr-surface;
    border-title-color: $tr-muted; border-title-style: bold;
}
#project-list:focus-within { border: round $tr-border-focus; border-title-color: $tr-primary; }
#project-table { height: 1fr; border: none; padding: 0; background: $tr-surface; }
#project-table > .datatable--header { background: $tr-surface; color: $tr-faint; text-style: bold; }
#project-table > .datatable--cursor { background: $tr-raised; color: $tr-text; text-style: bold; }
#project-table > .datatable--hover { background: $tr-raised; }
#content-panel {
    width: 1fr; height: 1fr; padding: 0 1;
    border: round $tr-border; background: $tr-surface;
    border-title-color: $tr-muted; border-title-style: bold;
    scrollbar-size-vertical: 1; scrollbar-background: $tr-surface;
    scrollbar-color: $tr-border; scrollbar-color-hover: $tr-faint; scrollbar-color-active: $tr-primary;
}
#content-panel:focus { border: round $tr-border-focus; border-title-color: $tr-primary; }
#content { width: 100%; height: auto; color: $tr-text; }
#welcome-actions { height: auto; margin-top: 1; }
#welcome-actions Button { margin-right: 1; }
#welcome-hint {
    height: auto; margin-top: 1; color: $tr-muted;
    border: round $tr-border; background: $tr-raised; padding: 0 1;
    align: left middle;
}
#welcome-hint Static { width: 1fr; height: auto; }
#welcome-hint Button { height: 1; min-width: 8; }
App { background: $tr-bg; color: $tr-text; }
Footer { background: $tr-surface; color: $tr-text; }
Footer FooterKey { background: $tr-surface; }
Footer .footer-key--key, FooterKey .footer-key--key { color: $tr-primary; background: $tr-surface; text-style: bold; }
Footer .footer-key--description, FooterKey .footer-key--description { color: $tr-text; background: $tr-surface; }
"""


class TraceApp(
    TraceActions,
    TraceState,
    TraceRendering,
    LobbyView,
    OverviewView,
    ViewParts,
    MetricsView,
    JournalView,
    ActivityView,
    GitView,
    CodeView,
    SettingsView,
    StandupView,
    SearchView,
    App[None],
):
    """Lobby of all projects, plus a full-width page for the project you open."""

    TITLE = ui_copy.APP_TITLE
    SUB_TITLE = ui_copy.APP_SUBTITLE
    CSS = THEME_CSS
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("q", "quit", "Quit"),
        Binding("question_mark", "show_help", "Help", key_display="?"),
        Binding("f1", "show_help", "Help", show=False, priority=True),
        Binding("colon", "command_palette", "Commands", key_display=":"),
        Binding("ctrl+p", "command_palette", "Commands", key_display="ctrl+p", show=False),
        Binding("o", "open_project", "Add repo"),
        Binding("n", "new_project", "New"),
        Binding("c", "clone_project", "Clone"),
        Binding("delete", "remove_project", "Remove", show=False),
        Binding("w", "open_web", "Web", show=False),
        Binding("v", "open_in", "Open in", show=False),
        Binding("v", "open_in_any", "Open in", show=False),
        Binding("R", "run_command", "Run", show=False),
        Binding("R", "run_command_any", "Run", show=False),
        Binding("slash", "search", "Search", key_display="/"),
        Binding("u", "standup", "Standup"),
        Binding("u", "standup_any", "Standup", show=False),
        Binding("S", "cycle_lobby_sort", "Sort"),
        Binding("F", "cycle_lobby_filter", "Filter"),
        Binding("escape", "goto('home')", "Lobby"),
        Binding("n", "new_note", "Note"),
        Binding("t", "new_task", "Task"),
        Binding("d", "new_decision", "Decision"),
        Binding("x", "complete_task", "Done"),
        Binding("e", "export_handoff", "Export", show=False),
        Binding("i", "index_code", "Index", show=False),
        Binding("i", "index_code_any", "Index", show=False),
        Binding("a", "scan_activity", "Scan", show=False),
        Binding("a", "scan_activity_any", "Scan", show=False),
        Binding("s", "sync_sessions", "Sessions", show=False),
        Binding("s", "sync_sessions_any", "Sessions", show=False),
        Binding("b", "backup_data", "Backup", show=False),
        Binding("b", "backup_data_any", "Backup", show=False),
        Binding("m", "import_todos", "TODOs", show=False),
        Binding("m", "import_todos_any", "TODOs", show=False),
        Binding("N", "new_note_editor", "Editor note", show=False),
        Binding("N", "new_note_editor_any", "Editor note", show=False),
        Binding("r", "refresh_view", "Refresh", show=False),
        Binding("E", "toggle_exit_note", "Exit note", show=False),
        Binding("T", "cycle_theme", "Theme"),
        Binding("f2", "cycle_theme", "Theme", show=False),
        Binding("1", "goto('overview')", "Resume", show=False),
        Binding("2", "goto('metrics')", "Metrics", show=False),
        Binding("3", "goto('journal')", "Journal", show=False),
        Binding("4", "goto('git')", "Git", show=False),
        Binding("5", "goto('activity')", "Activity", show=False),
        Binding("6", "goto('code')", "Code", show=False),
        Binding("7", "goto('settings')", "Settings", show=False),
        *[Binding(key, f"need_project('{key}')", show=False) for key in PROJECT_KEY_HINTS],
    ]

    def __init__(
        self,
        project: Project | None = None,
        intro: bool = True,
        theme: str | None = None,
        unregistered_root: Path | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__()
        settings = load_settings()
        apply_theme(theme or settings.get("theme", DEFAULT_THEME))
        self.registry = ProjectRegistry()
        self.active_project = project
        self.unregistered_root = unregistered_root
        self.current_view = "home"
        self.intro = intro and settings.get("motion", "on") != "off" and not reduce_motion()
        self._main: Screen | None = None
        self._boot_ids: list[str] = []
        self._states: dict[str, GitStatus] = {}
        self._history: dict[str, list[int]] = {}
        self._parts: dict[str, tuple[Text, Text, Text]] = {}
        self._metrics: dict[str, tuple[float, RepoMetrics | None]] = {}
        self._metrics_pending: set[str] = set()
        self._state_loaded_at: dict[str, datetime] = {}
        self._lobby_sort = "recent"
        self._lobby_filter = "all"
        self._last_search: tuple[str, list] = ("", [])
        self._standup_days = 1
        self._highlighted: str | None = None
        self._view_seq = 0
        self._overview_state: dict[str, tuple[GitStatus, list[int]]] = {}
        self._width = 120
        self._wide = False
        self._now = now or (lambda: datetime.now(UTC))
        self._project_opened_at: datetime | None = None
        self._active_visit_project: str | None = None
        self._note_added_this_session: bool = False
        self._exit_note_asked: bool = False
        self._terminal_hint_dismissed: bool = False

    def get_css_variables(self) -> dict[str, str]:
        variables = super().get_css_variables()
        variables.update(css_variables())
        return variables

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        yield Static(id="topbar", markup=False)
        with Horizontal(id="tabs"):
            for view, label, _short, _title in TABS:
                yield TabLabel(view, label)
        with Container(id="workspace"):
            with Vertical(id="project-list"):
                yield DataTable(id="project-table", cursor_type="row")
            with VerticalScroll(id="content-panel"):
                yield Static(id="content", markup=False)
                with Horizontal(id="welcome-actions"):
                    yield Button(ui_copy.WELCOME_ADD, id="welcome-add", variant="primary")
                    yield Button(ui_copy.WELCOME_NEW, id="welcome-new")
                    yield Button(ui_copy.WELCOME_CLONE, id="welcome-clone")
                with Horizontal(id="welcome-hint"):
                    yield Static(
                        "Tip: Windows Terminal renders these buttons better. Use the 'Got it' "
                        "button to hide this tip.",
                        id="terminal-hint-text",
                        markup=False,
                    )
                    yield Button(ui_copy.WELCOME_GOT_IT, id="welcome-dismiss-hint")
        yield Footer(show_command_palette=False)

    def on_mount(self) -> None:
        # The intro, dialogs and help are screens stacked on top of this one, and
        # App.query_one only searches the active screen, so keep a handle on the main
        # screen for every lookup. Background results can land while one of them is up.
        self._main = self.screen
        self._sync_builtin_theme()
        self._main.query_one("#project-list").border_title = "PROJECTS"
        table = self._main.query_one("#project-table", DataTable)
        table.add_column(" ", key="state", width=1)
        table.add_column("PROJECT", key="name", width=14)
        table.add_column("STATE", key="delta", width=7)
        table.add_column("30 DAYS", key="spark", width=10)
        self._width = self.size.width
        self._wide = self.size.width >= WIDE_WIDTH
        self._apply_responsive_layout(self.size.width)
        projects = self.registry.list_projects()
        self._boot_ids = [project.id for project in projects]
        for project in projects:
            self._add_project_row(project)
        if self.active_project:
            self._activate_project(self.active_project)
        else:
            self._render_view("home")
        self._start_state_load(projects)
        if self.intro:
            self.push_screen(IntroScreen())

    def on_resize(self, event) -> None:
        """Stack the lobby panels vertically on narrow terminals; re-flow column views."""
        if self._main is None:
            return
        self._width = event.size.width
        self._apply_responsive_layout(event.size.width)
        wide = event.size.width >= WIDE_WIDTH
        if wide != self._wide:
            self._wide = wide
            if self.current_view in self._parts:
                self._main.query_one("#content", Static).update(
                    self._columns_renderable(self.current_view)
                )

    def _apply_responsive_layout(self, width: int) -> None:
        assert self._main is not None
        narrow = width <= NARROW_WIDTH
        for label in self._main.query(TabLabel):
            short = next(s for view, _long, s, _t in TABS if view == label.target_view)
            long = next(lg for view, lg, _s, _t in TABS if view == label.target_view)
            label.update(short if narrow else long)
        workspace = self._main.query_one("#workspace", Container)
        project_list = self._main.query_one("#project-list", Vertical)
        content_panel = self._main.query_one("#content-panel", VerticalScroll)
        if narrow:
            workspace.styles.layout = "vertical"
            project_list.styles.width = "100%"
            project_list.styles.height = 9
            project_list.styles.min_height = 6
            project_list.styles.margin = (0, 0, 1, 0)
            content_panel.styles.min_height = 8
        else:
            workspace.styles.layout = "horizontal"
            project_list.styles.width = LIST_WIDTH
            project_list.styles.height = "1fr"
            project_list.styles.min_height = 0
            project_list.styles.margin = (0, 1, 0, 0)
            content_panel.styles.min_height = 0

    # ------------------------------------------------------- project list state

    def _add_project_row(self, project: Project) -> None:
        assert self._main is not None
        table = self._main.query_one("#project-table", DataTable)
        table.add_row(
            Text(glyph("node_open"), style=PALETTE["faint"]),
            project.name,
            Text(""),
            Text(""),
            key=project.id,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "welcome-add":
            self.action_open_project()
        elif button_id == "welcome-new":
            self.action_new_project()
        elif button_id == "welcome-clone":
            self.action_clone_project()
        elif button_id == "welcome-dismiss-hint":
            self._terminal_hint_dismissed = True
            self._sync_welcome_widgets(True)
