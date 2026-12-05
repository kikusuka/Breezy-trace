"""User-facing Breezy Trace copy.

Keep static words people see in the terminal here. Renderers may combine these
templates with live project, Git, and journal data, but should not invent their
own product language. Section headings are deliberately uppercase at render
time; ordinary messages use calm, direct sentences with a useful next step.
"""

APP_TITLE = "Breezy Trace"
APP_SUBTITLE = "by Breezy Labs"
APP_TAGLINE = "project memory for the terminal"
PRIVACY_PROMISE = (
    "Local-first: your data stays on this machine. Git is only ever read, never changed."
)

SAVE = "Save"
CANCEL = "Cancel"
CHOOSE_OR_CANCEL = "Enter to choose · Esc to cancel"
HELP_FOOTER = "Esc, ? or F1 to close · ↑ ↓ to scroll"
REQUIRED_FIELD = "{label} is required."

TABS: tuple[tuple[str, str, str, str], ...] = (
    ("home", "‹ Lobby", "‹ Lobby", "LOBBY"),
    ("overview", "Resume", "Resume", "RESUME"),
    ("metrics", "Metrics", "Stats", "METRICS"),
    ("journal", "Journal", "Note", "JOURNAL"),
    ("git", "Git", "Git", "GIT"),
    ("activity", "Activity", "Act", "ACTIVITY"),
    ("code", "Code", "Code", "CODE"),
    ("settings", "Settings", "Set", "SETTINGS"),
)
EXTRA_VIEW_TITLES = {"search": "SEARCH", "standup": "STANDUP"}

PROJECT_KEY_HINTS = {
    "n": "add a note",
    "t": "add a task",
    "d": "record a decision",
    "x": "complete a task",
    "e": "export a handoff",
    "w": "open the project on the web",
    "i": "index its code",
    "a": "scan its activity",
    "s": "sync agent sessions",
    "m": "import its TODOs",
    "N": "write a note in your editor",
    "v": "open it in your editor, file manager or terminal",
    "R": "run its tests or build",
}

# (title, explanation, action, action parameters)
LOBBY_PALETTE: tuple[tuple[str, str, str, tuple[object, ...]], ...] = (
    ("Help", "Show every key and manual feature.", "show_help", ()),
    ("Add a repository", "Add an existing Git repository.", "open_project", ()),
    ("New project", "Create a folder with an empty Git repository.", "new_project", ()),
    ("Clone from URL", "Clone a Git repository and add it.", "clone_project", ()),
    (
        "Remove project",
        "Forget the highlighted project; files are untouched.",
        "remove_project",
        (),
    ),
    ("Switch theme", "Switch between blue and midnight blue.", "cycle_theme", ()),
    ("Quit", "Close Breezy Trace.", "quit", ()),
)
PROJECT_PALETTE: tuple[tuple[str, str, str, tuple[object, ...]], ...] = (
    ("New note", "Add a note to this project's journal.", "new_note", ()),
    ("New task", "Add a task to this project.", "new_task", ()),
    ("Record a decision", "Record what was decided and why.", "new_decision", ()),
    ("Complete a task", "Mark one of this project's tasks done.", "complete_task", ()),
    ("Export a handoff", "Write a Markdown handoff.", "export_handoff", ()),
    ("Run tests or build", "Run one of the project's own commands.", "run_command", ()),
    ("Search everything", "Search notes, tasks and decisions.", "search", ()),
    ("Standup", "Commits, finished tasks and what is next.", "standup_any", ()),
    ("Index code", "Index symbols and imports.", "index_code_any", ()),
    ("Scan activity", "Take a read-only file activity snapshot.", "scan_activity_any", ()),
    ("Sync agent sessions", "Discover local session metadata.", "sync_sessions_any", ()),
    ("Back up data", "Create a portable database backup.", "backup_data_any", ()),
    ("Import TODOs", "Turn TODO and FIXME comments into tasks.", "import_todos_any", ()),
    ("Refresh", "Reload the current view.", "refresh_view", ()),
    ("Go to Resume", "Open the project's Resume page.", "goto", ("overview",)),
    ("Go to Metrics", "Open the project's Metrics page.", "goto", ("metrics",)),
    ("Go to Journal", "Open the project's Journal page.", "goto", ("journal",)),
    ("Go to Git", "Open the project's Git page.", "goto", ("git",)),
    ("Go to Activity", "Open the project's Activity page.", "goto", ("activity",)),
    ("Go to Code", "Open the project's Code page.", "goto", ("code",)),
    ("Go to Settings", "Open the project's Settings page.", "goto", ("settings",)),
    ("Go to lobby", "Return to the project lobby.", "goto", ("home",)),
    ("Switch theme", "Switch between blue and midnight blue.", "cycle_theme", ()),
    ("Quit", "Close Breezy Trace.", "quit", ()),
)

HELP_KEYS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Navigate",
        (
            ("Enter", "Open the selected project (lobby)"),
            ("↑ ↓", "Move through projects; scroll a page"),
            ("Esc", "Back to the lobby; close any dialog"),
            ("1 … 7", "Resume · Metrics · Journal · Git · Activity · Code · Settings"),
            ("o", "Add an existing repository · CLI: breezy-trace register PATH"),
            ("n (lobby)", "Create a new project · CLI: breezy-trace new NAME"),
            ("c (lobby)", "Clone a Git URL · CLI: breezy-trace clone URL"),
            ("Delete", "Remove the highlighted project; asks first and leaves your files alone"),
            ("w", "Open the project's Git host page in your browser"),
            ("v", "Open the project in an editor, File Explorer, or terminal"),
            ("R", "Run one of the project's detected commands"),
            (
                "u",
                "Show standup; press again for 3 and 7 days · CLI: breezy-trace standup [--days N]",
            ),
            ("/", "Search notes, tasks, and decisions · CLI: breezy-trace search QUERY"),
            ("S (lobby)", "Cycle project order: recent, name, attention"),
            ("F (lobby)", "Cycle project filter: all, needs attention"),
            (": / Ctrl+P", "Open the command palette with every action"),
            ("r", "Refresh the current view"),
            ("T / F2", "Switch theme; your choice is remembered"),
            ("? / F1", "Show this help from anywhere"),
            ("q", "Quit"),
        ),
    ),
    (
        "Do things (inside a project)",
        (
            ("n", 'Add a note · CLI: breezy-trace note "Title" --body "..."'),
            ("N", "Write a note in your editor · CLI: breezy-trace note"),
            ("t", 'Add a task · CLI: breezy-trace task "Title"'),
            ("d", 'Record a decision · CLI: breezy-trace decision "Title" "Decision"'),
            ("x", "Complete a task · CLI: breezy-trace done TASK_ID"),
            ("i", "Index code symbols and imports · CLI: breezy-trace code index"),
            ("a", "Scan the working tree for file activity · CLI: breezy-trace activity scan"),
            (
                "s",
                "Sync Claude Code / OpenCode session metadata · CLI: breezy-trace sessions --sync",
            ),
            (
                "m",
                "Turn TODO/FIXME comments into tasks without duplicates · CLI: breezy-trace todos [--import]",
            ),
            ("e", "Export a Markdown handoff · CLI: breezy-trace handoff [--out FILE]"),
            ("b", "Back up local data · CLI: breezy-trace backup"),
        ),
    ),
    (
        "Also from the shell",
        (
            ("status", "breezy-trace status · inspect · branches · resume"),
            (
                "code",
                "breezy-trace code search QUERY · imports [QUERY] · calls [QUERY] · languages",
            ),
            ("open", "breezy-trace open [PATH] adds a folder if needed and opens it"),
            (
                "explorer",
                "breezy-trace integrate install|uninstall|status adds a right-click Explorer entry",
            ),
            ("prompt", "breezy-trace prompt --init powershell|bash|zsh|starship"),
            ("journal", "breezy-trace journal · tasks [--all] · activity log · sessions"),
            ("projects", "breezy-trace register PATH · unregister · projects · restore FILE --yes"),
        ),
    ),
    (
        "Reading the screen",
        (
            ("●", "Project state: clean, uncommitted, unpushed, behind, or unknown"),
            ("± ↑ ↓ ✓", "Changed files, unpushed commits, commits behind upstream, and clean"),
            ("30 DAYS", "Commits per 3-day block; taller or darker means busier"),
            ("■ grid", "Commits per week for 12 weeks; darker blue means busier"),
            ("Since you…", "Resume: changes since you last opened the project"),
            ("Branch graph", "Git tab: commit lanes with branch, remote, and tag labels"),
            ("Dependency map", "Code tab: Python imports, hubs, and cycles after indexing"),
            ("TODO / FIXME", "Metrics tab: markers found in tracked files"),
            ("Streak", "Consecutive days with a commit; a quiet today does not break it"),
            ("Churn", "Lines added and removed over 30 days from Git history"),
            ("Hot files", "Files changed in the most commits over 30 days"),
            ("Rhythm", "When commits happen, by weekday and hour in the author’s local time"),
        ),
    ),
)

INTRO_KICKER = "B R E E Z Y"
INTRO_SMALL_TITLE = "T R A C E"
INTRO_SKIP = "any key to skip"
INTRO_REGISTRY = "registry"
INTRO_GIT_STATE = "git state"
INTRO_NEXT = "next"
INTRO_ATTENTION = "attention"
INTRO_EMPTY = "empty"
INTRO_ADD_REPOSITORY = "press o to add a repository"
INTRO_ALL_CLEAN = "all clean"

OPEN_PROJECT_TITLE = "OPEN A PROJECT FOLDER"
OPEN_PROJECT_HINT = "Drag a folder from Explorer into the box below, or paste its path."
OPEN_PROJECT_PLACEHOLDER = "Enter any folder path"
OPEN_PATH = "Open path"
USE_SELECTED_FOLDER = "Use selected folder"

WELCOME_ADD = "Add this folder"
WELCOME_NEW = "New project"
WELCOME_CLONE = "Clone from URL"
WELCOME_GOT_IT = "Got it"

NOT_GIT_TITLE = "NOT A GIT REPOSITORY"
NOT_GIT_LINES = (
    "Breezy Trace works with Git repositories.",
    "Create an empty Git repository in this folder and add it?",
    "Your existing files are not changed.",
)
CREATE_REPOSITORY = "Create repository"
COULD_NOT_OPEN_PROJECT = "Could not open project"
COULD_NOT_ADD_FOLDER = "Could not add the folder"
ADDED_PROJECT = 'Added "{name}" to Breezy Trace.'

EXIT_NOTE_TITLE = "LEAVE A NOTE FOR NEXT TIME?"
EXIT_NOTE_FIELD = "Note (optional; Enter skips)"
EXIT_NOTE_HINT = "Saved as 'Next time'. Empty Enter continues without saving."
NOTE_NOT_SAVED = "Your note was not saved. You can try again from the project journal."
PROJECT_GONE = "That project is no longer registered. Return to the lobby and choose another one."
VISIT_NOT_RECORDED = "Could not record this visit. Everything else still works."
NO_PROJECT = "Choose a project in the lobby, then press Enter."
REFRESHED = "Refreshed."

NEW_NOTE_TITLE = "NEW NOTE"
NEW_NOTE_FIELDS = (
    ("title", "Title", "What happened, or what comes next?"),
    ("body", "Details (optional)", ""),
)
NEW_NOTE_HINT = "Saved to this project's journal. Nothing is inferred."
NEW_TASK_TITLE = "NEW TASK"
NEW_TASK_FIELDS = (("title", "Task", "What needs doing?"), ("details", "Details (optional)", ""))
NEW_DECISION_TITLE = "RECORD A DECISION"
NEW_DECISION_FIELDS = (
    ("title", "Topic", "What was decided about?"),
    ("decision", "Decision", "What did you decide?"),
    ("context", "Why (optional)", ""),
)
NEW_DECISION_HINT = "Decisions appear on Resume so you can remember the reasoning later."
NOTE_SAVED = "Note saved."
TASK_ADDED = "Task added."
DECISION_RECORDED = "Decision recorded."
TASK_COMPLETED = "Task completed."
NO_OPEN_TASKS = "This project has no open tasks. Add one with t."
COMPLETE_TASK_TITLE = "COMPLETE A TASK"
NOT_SAVED = "Not saved"
WORKING = "Working"
JOB_IN_PROGRESS = "{label}…"
JOB_FAILED = "{label} failed"
NOTE_CANCELLED = "Nothing was written, so the note was cancelled."
COULD_NOT_OPEN_EDITOR = "Could not open an editor"
