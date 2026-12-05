"""View registry: tab order, titles and the constants every mixin shares."""

from breezy_trace.ui import copy as ui_copy

# (view id, tab label, short tab label for narrow terminals, panel title)
TABS = ui_copy.TABS
VIEW_TITLES = {view: title for view, _label, _short, title in TABS}
VIEW_TITLES.update(ui_copy.EXTRA_VIEW_TITLES)
LOBBY_VIEWS = ("home", "search", "standup")
ASYNC_VIEWS = frozenset({"overview", "git", "activity", "code"})
PROJECT_VIEWS = frozenset({"overview", "metrics", "journal", "git", "activity", "code", "settings"})
COLUMN_VIEWS = ("overview", "metrics")
PROJECT_ONLY_ACTIONS = frozenset(
    {"new_note", "new_task", "new_decision", "complete_task", "export_handoff", "open_web"}
)
# Keys that always work but are only *advertised* in the footer where they are relevant;
# a hidden "_any" twin keeps the key live everywhere else.
CONTEXT_KEYS: dict[str, frozenset[str]] = {
    "index_code": frozenset({"code"}),
    "scan_activity": frozenset({"activity"}),
    "sync_sessions": frozenset({"activity"}),
    "backup_data": frozenset({"home", "settings"}),
    "standup": frozenset({"home", "standup"}),
    "import_todos": frozenset({"metrics"}),
    "new_note_editor": frozenset({"journal"}),
    "open_in": frozenset({"overview"}),
    "run_command": frozenset({"overview"}),
}

# Keys that only make sense inside a project. Outside one they explain themselves
# instead of silently doing nothing.
PROJECT_KEY_HINTS = ui_copy.PROJECT_KEY_HINTS
LOBBY_ONLY_ACTIONS = frozenset(
    {
        "open_project",
        "remove_project",
        "new_project",
        "clone_project",
        "cycle_lobby_sort",
        "cycle_lobby_filter",
    }
)

NARROW_WIDTH = 80
WIDE_WIDTH = 100
HISTORY_DAYS = 84
LIST_WIDTH = 42
METRICS_TTL_SECONDS = 120
