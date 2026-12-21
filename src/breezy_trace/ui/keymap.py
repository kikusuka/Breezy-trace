"""The one keymap: every key, its action, where it works, and its copy.

``BINDINGS`` on the app, ``check_action`` filtering, the footer, the help
screen and the command palette all derive from :data:`COMMANDS` — change a
key here and every surface follows. View sets are explicit frozensets so a
command's reach is readable at a glance; ``None`` means every main-screen
view. Command order is the order help and the palette present them.
"""

from dataclasses import dataclass

from textual.binding import Binding

# ---------------------------------------------------------------- view groups

HOME_VIEWS = frozenset({"home"})
STANDUP_VIEWS = frozenset({"standup"})
HOME_OR_STANDUP = HOME_VIEWS | STANDUP_VIEWS
HOME_OR_SETTINGS = frozenset({"home", "settings"})
OVERVIEW_VIEWS = frozenset({"overview"})
METRICS_VIEWS = frozenset({"metrics"})
JOURNAL_VIEWS = frozenset({"journal"})
ACTIVITY_VIEWS = frozenset({"activity"})
CODE_VIEWS = frozenset({"code"})
PROJECT_VIEWS = frozenset({"overview", "metrics", "journal", "git", "activity", "code", "settings"})
LOBBY_VIEWS = frozenset({"home", "search", "standup"})
ALL_VIEWS = LOBBY_VIEWS | PROJECT_VIEWS

# Help-screen sections a command can contribute a row to.
NAV = "Navigate"
DO = "Do things (inside a project)"


@dataclass(frozen=True, slots=True)
class KeyCommand:
    """One key binding plus everything the UI surfaces need to describe it."""

    action: str
    key: str | None = None  # None = palette-only command, no key binding
    action_string: str | None = None  # binding action when it carries params
    params: tuple[object, ...] = ()  # params for palette run_action/goto
    label: str = ""  # footer label
    key_display: str | None = None
    help: str = ""  # help meaning; also the palette help unless overridden
    help_key: str | None = None  # key column in help (defaults to the key)
    help_section: str | None = None  # NAV or DO; None = not listed in help
    views: frozenset[str] | None = None  # active views; None = all views
    footer: bool = True  # candidate for the footer bar
    priority: bool = False
    palette: str | None = None  # "lobby", "project" or "both"
    palette_title: str | None = None
    palette_help: str | None = None


_GOTO_TABS = (
    (1, "overview", "Resume"),
    (2, "metrics", "Metrics"),
    (3, "journal", "Journal"),
    (4, "git", "Git"),
    (5, "activity", "Activity"),
    (6, "code", "Code"),
    (7, "map", "Map"),
    (8, "settings", "Settings"),
)

COMMANDS: tuple[KeyCommand, ...] = (
    # ---------------------------------------------------------- navigate
    KeyCommand(
        "goto",
        "escape",
        action_string="goto('home')",
        params=("home",),
        label="Lobby",
        help="Back to the lobby; close any dialog",
        help_key="Esc",
        help_section=NAV,
        footer=True,
        palette="project",
        palette_title="Go to lobby",
        palette_help="Return to the project lobby.",
    ),
    *(
        KeyCommand(
            "goto",
            str(number),
            action_string=f"goto('{view}')",
            params=(view,),
            label=title,
            footer=False,
            palette="project",
            palette_title=f"Go to {title}",
            palette_help=f"Open the project's {title} page.",
        )
        for number, view, title in _GOTO_TABS
    ),
    KeyCommand(
        "open_project",
        "o",
        label="Add repo",
        help="Add an existing repository · CLI: breezy-trace register PATH",
        help_key="o",
        help_section=NAV,
        views=HOME_VIEWS,
        footer=True,
        palette="lobby",
        palette_title="Add a repository",
        palette_help="Add an existing Git repository.",
    ),
    KeyCommand(
        "new_project",
        "n",
        label="New",
        help="Create a new project · CLI: breezy-trace new NAME",
        help_key="n (lobby)",
        help_section=NAV,
        views=HOME_VIEWS,
        footer=True,
        palette="lobby",
        palette_title="New project",
        palette_help="Create a folder with an empty Git repository.",
    ),
    KeyCommand(
        "clone_project",
        "c",
        label="Clone",
        help="Clone a Git URL · CLI: breezy-trace clone URL",
        help_key="c (lobby)",
        help_section=NAV,
        views=HOME_VIEWS,
        footer=True,
        palette="lobby",
        palette_title="Clone from URL",
        palette_help="Clone a Git repository and add it.",
    ),
    KeyCommand(
        "remove_project",
        "delete",
        label="Remove",
        help="Remove the highlighted project; asks first and leaves your files alone",
        help_key="Delete",
        help_section=NAV,
        views=HOME_VIEWS,
        footer=False,
        palette="lobby",
        palette_title="Remove project",
        palette_help="Forget the highlighted project; files are untouched.",
    ),
    KeyCommand(
        "cycle_lobby_sort",
        "S",
        label="Sort",
        help="Cycle project order: recent, name, attention",
        help_key="S (lobby)",
        help_section=NAV,
        views=HOME_VIEWS,
        footer=True,
    ),
    KeyCommand(
        "cycle_lobby_filter",
        "F",
        label="Filter",
        help="Cycle project filter: all, needs attention",
        help_key="F (lobby)",
        help_section=NAV,
        views=HOME_VIEWS,
        footer=True,
    ),
    KeyCommand(
        "open_web",
        "w",
        label="Web",
        help="Open the project's Git host page in your browser",
        help_key="w",
        help_section=NAV,
        views=PROJECT_VIEWS,
        footer=False,
    ),
    KeyCommand(
        "open_in",
        "v",
        label="Open in",
        help="Open the project in an editor, File Explorer, or terminal",
        help_key="v",
        help_section=NAV,
        views=OVERVIEW_VIEWS,
        footer=False,
    ),
    KeyCommand(
        "open_in_any",
        "v",
        label="Open in",
        footer=False,
        views=PROJECT_VIEWS - OVERVIEW_VIEWS,
    ),
    KeyCommand(
        "run_command",
        "R",
        label="Run",
        help="Run one of the project's detected commands",
        help_key="R",
        help_section=NAV,
        views=OVERVIEW_VIEWS,
        footer=False,
        palette="project",
        palette_title="Run tests or build",
        palette_help="Run one of the project's own commands.",
    ),
    KeyCommand(
        "run_command_any",
        "R",
        label="Run",
        footer=False,
        views=PROJECT_VIEWS - OVERVIEW_VIEWS,
    ),
    KeyCommand(
        "standup",
        "u",
        label="Standup",
        help="Show standup; press again for 3 and 7 days · CLI: breezy-trace standup [--days N]",
        help_key="u",
        help_section=NAV,
        views=HOME_OR_STANDUP,
        footer=True,
        palette="both",
        palette_title="Standup",
        palette_help="Commits, finished tasks and what is next.",
    ),
    KeyCommand(
        "standup_any",
        "u",
        label="Standup",
        footer=False,
        views=ALL_VIEWS - HOME_OR_STANDUP,
    ),
    KeyCommand(
        "weekly_review",
        key=None,
        label="Review",
        views=HOME_OR_STANDUP,
        footer=False,
        palette="both",
        palette_title="Weekly review",
        palette_help="Retrospective: focus, decisions, shipped work and what is still open.",
    ),
    KeyCommand(
        "search",
        "slash",
        label="Search",
        key_display="/",
        help="Search notes, tasks, and decisions · CLI: breezy-trace search QUERY",
        help_key="/",
        help_section=NAV,
        footer=True,
        palette="both",
        palette_title="Search everything",
        palette_help="Search notes, tasks and decisions.",
    ),
    # ------------------------------------------------------ do things
    KeyCommand(
        "new_note",
        "n",
        label="Note",
        help='Add a note · CLI: breezy-trace note "Title" --body "..."',
        help_key="n",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="New note",
        palette_help="Add a note to this project's journal.",
    ),
    KeyCommand(
        "new_note_editor",
        "N",
        label="Editor note",
        help="Write a note in your editor · CLI: breezy-trace note",
        help_key="N",
        help_section=DO,
        views=JOURNAL_VIEWS,
        footer=False,
    ),
    KeyCommand(
        "new_note_editor_any",
        "N",
        label="Editor note",
        footer=False,
        views=PROJECT_VIEWS - JOURNAL_VIEWS,
    ),
    KeyCommand(
        "pin_note",
        "p",
        label="Pin",
        help="Pin or unpin a journal note · CLI: breezy-trace pin|unpin NOTE_ID",
        help_key="p",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Pin a note",
        palette_help="Pin a journal note so it stands out, or unpin it.",
    ),
    KeyCommand(
        "edit_note",
        key=None,
        label="Edit note",
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Edit a note",
        palette_help="Change a journal note's title or body.",
    ),
    KeyCommand(
        "new_task",
        "t",
        label="Task",
        help='Add a task · CLI: breezy-trace task "Title"',
        help_key="t",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="New task",
        palette_help="Add a task to this project.",
    ),
    KeyCommand(
        "new_decision",
        "d",
        label="Decision",
        help='Record a decision · CLI: breezy-trace decision "Title" "Decision"',
        help_key="d",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="Record a decision",
        palette_help="Record what was decided and why.",
    ),
    KeyCommand(
        "supersede_decision",
        "D",
        label="Replace",
        help="Mark a decision as replaced by a newer one · CLI: breezy-trace supersede OLD NEW",
        help_key="D",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="Replace a decision",
        palette_help="Mark one decision as replaced by another active one.",
    ),
    KeyCommand(
        "reinstate_decision",
        key=None,
        label="Restore",
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Restore a decision",
        palette_help="Bring a replaced decision back to active.",
    ),
    KeyCommand(
        "delete_event",
        key=None,
        label="Delete event",
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Delete a timeline event",
        palette_help="Soft-delete one timeline entry; the row is kept and restorable.",
    ),
    KeyCommand(
        "complete_task",
        "x",
        label="Done",
        help="Complete a task · CLI: breezy-trace done TASK_ID",
        help_key="x",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="Complete a task",
        palette_help="Mark one of this project's tasks done.",
    ),
    KeyCommand(
        "reopen_task",
        "X",
        label="Reopen",
        help="Reopen a completed task · CLI: breezy-trace reopen TASK_ID",
        help_key="X",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="Reopen a task",
        palette_help="Move one of this project's completed tasks back to open.",
    ),
    KeyCommand(
        "focus_session",
        "f",
        label="Focus",
        help="Start or end a focus session · CLI: breezy-trace focus start|stop",
        help_key="f",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=True,
        palette="project",
        palette_title="Focus session",
        palette_help="Start a focus session, or end the open one.",
    ),
    KeyCommand(
        "install_hooks",
        key=None,
        label="Hooks",
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Install Git hooks",
        palette_help="Record commits and merges on the timeline (opt-in).",
    ),
    KeyCommand(
        "uninstall_hooks",
        key=None,
        label="Hooks",
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Remove Git hooks",
        palette_help="Remove the Breezy Trace-managed Git hooks.",
    ),
    KeyCommand(
        "index_code",
        "i",
        label="Map",
        help="Map the project's code: symbols and imports · CLI: breezy-trace code index",
        help_key="i",
        help_section=DO,
        views=CODE_VIEWS,
        footer=False,
        palette="project",
        palette_title="Map code",
        palette_help="Map symbols and imports so Trace can answer 'who uses this?'.",
    ),
    KeyCommand(
        "index_code_any",
        "i",
        label="Map",
        footer=False,
        views=PROJECT_VIEWS - CODE_VIEWS,
    ),
    KeyCommand(
        "scan_activity",
        "a",
        label="Scan",
        help="Scan the working tree for file activity · CLI: breezy-trace activity scan",
        help_key="a",
        help_section=DO,
        views=ACTIVITY_VIEWS,
        footer=False,
        palette="project",
        palette_title="Scan activity",
        palette_help="Take a read-only file activity snapshot.",
    ),
    KeyCommand(
        "scan_activity_any",
        "a",
        label="Scan",
        footer=False,
        views=PROJECT_VIEWS - ACTIVITY_VIEWS,
    ),
    KeyCommand(
        "sync_sessions",
        "s",
        label="Sessions",
        help="Find local AI coding sessions — metadata only, never prompts · CLI: breezy-trace sessions --sync",
        help_key="s",
        help_section=DO,
        views=ACTIVITY_VIEWS,
        footer=False,
        palette="project",
        palette_title="Find AI sessions",
        palette_help="Find local AI-assistant sessions; reads metadata only.",
    ),
    KeyCommand(
        "sync_sessions_any",
        "s",
        label="Sessions",
        footer=False,
        views=PROJECT_VIEWS - ACTIVITY_VIEWS,
    ),
    KeyCommand(
        "backup_data",
        "b",
        label="Backup",
        help="Back up local data · CLI: breezy-trace backup",
        help_key="b",
        help_section=DO,
        views=HOME_OR_SETTINGS,
        footer=False,
        palette="project",
        palette_title="Back up data",
        palette_help="Create a portable database backup.",
    ),
    KeyCommand(
        "backup_data_any",
        "b",
        label="Backup",
        footer=False,
        views=ALL_VIEWS - HOME_OR_SETTINGS,
    ),
    KeyCommand(
        "import_todos",
        "m",
        label="TODOs",
        help="Turn TODO/FIXME comments into tasks without duplicates · CLI: breezy-trace todos [--import]",
        help_key="m",
        help_section=DO,
        views=METRICS_VIEWS,
        footer=False,
        palette="project",
        palette_title="Import TODOs",
        palette_help="Turn TODO and FIXME comments into tasks.",
    ),
    KeyCommand(
        "import_todos_any",
        "m",
        label="TODOs",
        footer=False,
        views=PROJECT_VIEWS - METRICS_VIEWS,
    ),
    KeyCommand(
        "export_handoff",
        "e",
        label="Export",
        help="Write a 'where you left off' brief for an AI assistant · CLI: breezy-trace handoff [--out FILE]",
        help_key="e",
        help_section=DO,
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Write an AI handoff",
        palette_help="Write a Markdown brief an AI assistant can pick up from.",
    ),
    KeyCommand(
        "project_map",
        "M",
        label="Map",
        help="Open the project map · CLI: breezy-trace map",
        help_key="M",
        help_section=NAV,
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Open the project map",
        palette_help="Clustered, layered view of the code index.",
    ),
    KeyCommand(
        "export_context",
        key=None,
        label="Context file",
        views=PROJECT_VIEWS,
        footer=False,
        palette="project",
        palette_title="Write an agent context file",
        palette_help="Write a safe-to-commit 'how to work here' doc for AI coding assistants.",
    ),
    # ---------------------------------------------------------- meta keys
    KeyCommand(
        "command_palette",
        "colon",
        label="Commands",
        key_display=":",
        help="Open the command palette with every action",
        help_key=": / Ctrl+P",
        help_section=NAV,
        footer=True,
    ),
    KeyCommand(
        "command_palette",
        "ctrl+p",
        label="Commands",
        key_display="ctrl+p",
        footer=False,
    ),
    KeyCommand(
        "refresh_view",
        "r",
        label="Refresh",
        help="Refresh the current view",
        help_key="r",
        help_section=NAV,
        footer=False,
        palette="project",
        palette_title="Refresh",
        palette_help="Reload the current view.",
    ),
    KeyCommand(
        "cycle_theme",
        "T",
        label="Theme",
        help="Switch theme; your choice is remembered",
        help_key="T / F2",
        help_section=NAV,
        footer=True,
        palette="both",
        palette_title="Switch theme",
        palette_help="Switch between the available themes.",
    ),
    KeyCommand("cycle_theme", "f2", label="Theme", footer=False),
    KeyCommand(
        "show_help",
        "question_mark",
        label="Help",
        key_display="?",
        help="Show this help from anywhere",
        help_key="? / F1",
        help_section=NAV,
        footer=True,
        palette="both",
        palette_title="Help",
        palette_help="Show every key and manual feature.",
    ),
    KeyCommand("show_help", "f1", label="Help", footer=False, priority=True),
    KeyCommand(
        "quit",
        "q",
        label="Quit",
        help="Close Breezy Trace.",
        help_key="q",
        help_section=NAV,
        footer=True,
        palette="both",
        palette_title="Quit",
        palette_help="Close Breezy Trace.",
    ),
    KeyCommand(
        "toggle_exit_note",
        "E",
        label="Exit note",
        footer=False,
    ),
    KeyCommand(
        "take_tour",
        key=None,
        label="Tour",
        palette="both",
        palette_title="Take the tour",
        palette_help="Replay the first-run welcome tour.",
        footer=False,
    ),
    KeyCommand(
        "show_features",
        key=None,
        label="Features",
        help="Browse every feature, including the ones without a key",
        help_key=":",
        help_section=NAV,
        footer=False,
        palette="both",
        palette_title="Browse all features",
        palette_help="Every capability, grouped — keys, palette paths and CLI commands.",
    ),
    KeyCommand(
        "connect_ai",
        key=None,
        label="Connect",
        help="Let an AI assistant (Claude, Cursor, Windsurf) see this project",
        help_key=":",
        help_section=NAV,
        footer=False,
        palette="both",
        palette_title="Connect an AI assistant",
        palette_help="Wire Claude, Cursor or Windsurf to your project memory.",
    ),
    KeyCommand(
        "run_doctor",
        key=None,
        label="Doctor",
        help="Run the health check: install, database, Git and agent connection",
        help_key=":",
        help_section=NAV,
        footer=False,
        palette="both",
        palette_title="Run a health check",
        palette_help="Verify the install, database, Git and the AI-assistant connection.",
    ),
    KeyCommand(
        "dismiss_checklist",
        key=None,
        label="Checklist",
        views=HOME_VIEWS,
        footer=False,
        palette="lobby",
        palette_title="Hide the get-started list",
        palette_help="Dismiss the checklist shown on the lobby.",
    ),
)

# Keys that only make sense inside a project. Outside one they explain themselves
# instead of silently doing nothing: each maps the key to the hint shown.
PROJECT_KEY_HINTS: dict[str, str] = {
    "n": "add a note",
    "p": "pin a note",
    "f": "start a focus session",
    "t": "add a task",
    "d": "record a decision",
    "D": "replace a decision",
    "x": "complete a task",
    "X": "reopen a task",
    "e": "write an AI handoff brief",
    "w": "open the project on the web",
    "i": "map its code",
    "a": "scan its activity",
    "s": "find AI sessions",
    "m": "import its TODOs",
    "N": "write a note in your editor",
    "v": "open it in your editor, file manager or terminal",
    "R": "run its tests or build",
}


def bindings() -> list[Binding]:
    """Every Textual binding the app needs, generated from the table.

    Commands with ``key=None`` are palette-only and produce no binding.
    """
    return [
        Binding(
            command.key,
            command.action_string or command.action,
            command.label or command.action,
            key_display=command.key_display,
            show=command.footer,
            priority=command.priority,
        )
        for command in COMMANDS
        if command.key is not None
    ]


def stub_bindings() -> list[Binding]:
    """Hidden ``need_project`` fallbacks so project keys explain themselves."""
    return [Binding(key, f"need_project('{key}')", show=False) for key in PROJECT_KEY_HINTS]


def action_views(action: str) -> frozenset[str] | None:
    """Views where ``action`` may run, unioned across its commands.

    ``None`` means unrestricted. ``check_action`` combines this with its
    special cases (``need_project`` and ``goto('home')``).
    """
    views = [command.views for command in COMMANDS if command.action == action]
    if not views or any(command_views is None for command_views in views):
        return None
    return frozenset().union(*views)


def palette_commands(scope: str) -> list[KeyCommand]:
    """Commands offered by the command palette for ``scope`` (lobby/project)."""
    return [command for command in COMMANDS if command.palette in (scope, "both")]


def help_rows() -> dict[str, list[tuple[str, str]]]:
    """Help-screen rows grouped by section, in keymap order."""
    rows: dict[str, list[tuple[str, str]]] = {}
    for command in COMMANDS:
        if command.help_section is None:
            continue
        key = command.help_key or command.key_display or command.key
        rows.setdefault(command.help_section, []).append((key, command.help))
    return rows
