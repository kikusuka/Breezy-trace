"""User-facing Breezy Trace copy.

Keep static words people see in the terminal here. Renderers may combine these
templates with live project, Git, and journal data, but should not invent their
own product language. Section headings are deliberately uppercase at render
time; ordinary messages use calm, direct sentences with a useful next step.
"""

from breezy_trace.ui import keymap as _keymap
from breezy_trace.ui.keymap import DO as _HELP_DO
from breezy_trace.ui.keymap import NAV as _HELP_NAV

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
    ("map", "Map", "Map", "MAP"),
    ("settings", "Settings", "Set", "SETTINGS"),
)
EXTRA_VIEW_TITLES = {"search": "SEARCH", "standup": "STANDUP"}

# Rows that are not single keys (widgets, ranges) lead the generated key rows.
_MANUAL_NAV_ROWS: tuple[tuple[str, str], ...] = (
    ("Enter", "Open the selected project (lobby)"),
    ("↑ ↓", "Move through projects; scroll a page"),
    ("1 … 8", "Resume · Metrics · Journal · Git · Activity · Code · Map · Settings"),
)

_HELP_KEY_ROWS = _keymap.help_rows()

HELP_KEYS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Navigate",
        _MANUAL_NAV_ROWS + tuple(_HELP_KEY_ROWS.get(_HELP_NAV, ())),
    ),
    (
        "Do things (inside a project)",
        tuple(_HELP_KEY_ROWS.get(_HELP_DO, ())),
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
            ("Dependency map", "Code tab: Python imports, hubs, and cycles after mapping (i)"),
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
WELCOME_DEMO = "Try the demo"
WELCOME_GOT_IT = "Got it"

TOUR_TITLE = "BREEZY TRACE TOUR"
TOUR_STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Welcome",
        (
            "Trace gives any project a memory: where you left off, what is next,",
            "and every note, task and decision you have recorded. All of it local.",
            "",
            "This takes about thirty seconds. Press → or Enter to continue.",
        ),
    ),
    (
        "The lobby",
        (
            "Every project you register lives here. The top section shows where",
            "you left off in each one — last visit, last note, open tasks.",
            "",
            "o adds a repository · n creates one · c clones a URL.",
            "New here? 'Try the demo' builds a populated example project.",
        ),
    ),
    (
        "Resume is the hero",
        (
            "Opening a project lands on Resume: your last visit, what is next,",
            "a timeline of recent activity, and the state of your working tree.",
            "",
            "1–7 jump between Resume, Metrics, Journal, Git, Activity, Code, Settings.",
        ),
    ),
    (
        "Capture context as you go",
        (
            "n leaves a note · t adds a task · d records a decision · x completes",
            "a task · / searches everything you have recorded.",
            "",
            "Everything stays in a local SQLite file. Nothing leaves this machine.",
        ),
    ),
    (
        "Find anything, anytime",
        (
            "? opens help · : opens the command palette · T switches theme ·",
            "Esc returns to the lobby · q quits.",
            "",
            "Replay this tour any time: : → Take the tour.",
        ),
    ),
)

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
NEW_TASK_FIELDS = (
    ("title", "Task", "What needs doing?"),
    ("details", "Details (optional)", ""),
    ("priority", "Priority (high, normal or low)", "normal"),
    ("due", "Due date YYYY-MM-DD (optional)", ""),
)
NEW_DECISION_TITLE = "RECORD A DECISION"
NEW_DECISION_FIELDS = (
    ("title", "Topic", "What was decided about?"),
    ("decision", "Decision", "What did you decide?"),
    ("context", "Why (optional)", ""),
)
NEW_DECISION_HINT = "Decisions appear on Resume so you can remember the reasoning later."

FOCUS_TITLE = "START A FOCUS SESSION"
FOCUS_FIELDS = (("intent", "Intent (optional)", "What are you heads-down on?"),)
FOCUS_HINT = (
    "Trace notes the session on the project timeline. "
    "Press f again to end it — one session at a time."
)
FOCUS_STARTED = "Focus session started. Press f again when you're done."
FOCUS_ENDED = "Focus session ended."
FOCUS_NOT_RECORDED = "Could not record the focus session."
NOTE_SAVED = "Note saved."
TASK_ADDED = "Task added."
DECISION_RECORDED = "Decision recorded."
TASK_COMPLETED = "Task completed."
TASK_REOPENED = "Task reopened."
NO_OPEN_TASKS = "This project has no open tasks. Add one with t."
NO_DONE_TASKS = "This project has no completed tasks to reopen."
COMPLETE_TASK_TITLE = "COMPLETE A TASK"
REOPEN_TASK_TITLE = "REOPEN A TASK"
SUPERSEDE_PICK_TITLE = "WHICH DECISION IS REPLACED?"
SUPERSEDE_BY_TITLE = "REPLACED BY WHICH DECISION?"
REINSTATE_PICK_TITLE = "RESTORE WHICH DECISION?"
DECISION_SUPERSEDED = "Decision marked as replaced."
DECISION_REINSTATED = "Decision restored to active."
NO_ACTIVE_DECISIONS = "This project has no active decisions to replace."
NO_SUPERSEDED_DECISIONS = "This project has no replaced decisions to restore."
NEED_TWO_ACTIVE_DECISIONS = "Superseding needs two active decisions — record the replacement first."
PIN_PICK_TITLE = "PIN OR UNPIN A NOTE"
EDIT_PICK_TITLE = "EDIT WHICH NOTE?"
NOTE_PINNED = "Note pinned."
NOTE_UNPINNED = "Note unpinned."
NOTE_UPDATED = "Note updated."
NO_NOTES_TO_EDIT = "This project has no notes to edit."
DELETE_EVENT_PICK_TITLE = "DELETE WHICH TIMELINE EVENT?"
DELETE_EVENT_CONFIRM = "Hide this event from the timeline? The row is kept and can be restored."
EVENT_DELETED = "Event hidden from the timeline."
NO_EVENTS_TO_DELETE = "This project has no timeline events to delete."
NOT_SAVED = "Not saved"
WORKING = "Working"
JOB_IN_PROGRESS = "{label}…"
JOB_FAILED = "{label} failed"
NOTE_CANCELLED = "Nothing was written, so the note was cancelled."
COULD_NOT_OPEN_EDITOR = "Could not open an editor"
HOOKS_INSTALLED = "Git hooks installed — commits will appear on the timeline."
HOOKS_ALREADY_INSTALLED = "Git hooks are already installed."
HOOKS_REMOVED = "Git hooks removed."
HOOKS_NONE_INSTALLED = "No Breezy Trace hooks were installed."
HOOKS_NOT_A_REPO = "This project is not a Git repository, so hooks cannot be installed."
SECRET_WARNING = (
    "This looks like it contains a credential ({kinds}). Stored locally only; "
    "exports redact secrets automatically."
)

FEATURES_TITLE = "EVERYTHING BREEZY TRACE CAN DO"
DOCTOR_TITLE = "HEALTH CHECK"
DOCTOR_RUNNING = "Running health checks…"
DOCTOR_FOOT_OK = "All checks passed. Nothing needs attention."
DOCTOR_FOOT_WARN = "{warnings} warning(s) — review the list above; nothing is broken."
DOCTOR_FOOT_FAIL = "{failures} check(s) failed — see 'breezy-trace doctor' for details."
CONNECT_TITLE = "CONNECT AN AI ASSISTANT"
CONNECT_WRITES_OFF = "Enter: connect · w: also allow writes · Esc: close"
CONNECT_WRITES_ON = "Enter: connect · w: writes ON (assistant can add notes/tasks) · Esc: close"
CONNECT_RUNNING = "Connecting {name}…"
CONNECT_DONE = "Connected {name}. Restart the app to pick it up."
CONNECT_FAILED = "Could not connect {name}: {error}"
CONNECT_UNAVAILABLE = "{name} does not look installed on this machine."

CHECKLIST_TITLE = "GET STARTED"
CHECKLIST_DONE = "✓"
CHECKLIST_TIP = "Try next: : palette · u standup · e AI brief · breezy-trace doctor"
CHECKLIST_HIDE = "Hide this list: : → Hide the get-started list"
