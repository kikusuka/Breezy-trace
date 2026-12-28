"""Command-line entry point."""

import argparse
import io
import os
import sqlite3
import sys
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from breezy_trace import __version__
from breezy_trace.cli.output import (
    _stdout_text,
    emit_json,
    emit_kv,
    emit_rows,
    jsonable,
    utf8_stdio,
)
from breezy_trace.cli.prompt import SHELLS, SNIPPETS, prompt_segment
from breezy_trace.core.backup import backup_database, restore_database
from breezy_trace.core.config import data_dir, database_path
from breezy_trace.core.events import (
    list_events,
    record_event,
    restore_event,
    soft_delete_event,
)
from breezy_trace.core.models import Project
from breezy_trace.core.resume import KIND_GLYPHS, OpenTask, ResumeInput, next_up_items
from breezy_trace.core.time import format_date, format_when
from breezy_trace.services import integrate
from breezy_trace.services.actions import (
    build_context,
    build_handoff,
    clone_project,
    create_project,
    import_todos,
    resolve_open_target,
)
from breezy_trace.services.activity import FileActivityStore
from breezy_trace.services.agents import AgentSessionStore
from breezy_trace.services.call_graph import PythonCallGraph
from breezy_trace.services.code_index import PythonCodeIndex
from breezy_trace.services.codemap import build_map
from breezy_trace.services.editor import NOTE_TEMPLATE, EditorError, edit_text, parse_note_text
from breezy_trace.services.focus import (
    end_focus,
    link_session_commits,
    list_focus,
    start_focus,
)
from breezy_trace.services.git import (
    branch_intelligence,
    changed_files,
    commits_between,
    head_commit,
    hooks_dir,
    inspect_details,
    inspect_status,
    recent_commits,
)
from breezy_trace.services.hooks import (
    MANAGED_HOOKS,
    hook_status,
    install_hooks,
    uninstall_hooks,
)
from breezy_trace.services.impact import CodeImpact
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.metrics import find_todos
from breezy_trace.services.polyglot_index import LANGUAGE_EXTENSIONS, TreeSitterCodeIndex
from breezy_trace.services.registry import ProjectError, ProjectRegistry, project_root_reason
from breezy_trace.services.remotes import parse_remote_url
from breezy_trace.services.review import collect_review, format_review
from breezy_trace.services.secrets import find_secrets
from breezy_trace.services.standup import collect_standup, format_standup
from breezy_trace.services.testrunner import run_project_tests
from breezy_trace.services.testruns import TestRunStore, summarize
from breezy_trace.ui.visuals import basic_glyphs


def _run_tui(
    args: argparse.Namespace,
    project: Project | None = None,
    unregistered_root: Path | None = None,
) -> None:
    """Import the terminal UI only when it is needed, so shell commands and the prompt
    segment start fast."""
    from breezy_trace.ui.app import TraceApp

    TraceApp(
        project=project,
        intro=_intro_enabled(args),
        unregistered_root=unregistered_root,
    ).run()


def _intro_enabled(args: argparse.Namespace) -> bool:
    return not (args.no_intro or os.environ.get("BREEZY_TRACE_NO_INTRO"))


def _add_output_flags(parser: argparse.ArgumentParser) -> None:
    """``--plain``/``--json`` machine-readable output for read commands."""
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--plain",
        action="store_true",
        help="Stable tab-separated output for scripts.",
    )
    group.add_argument(
        "--json",
        action="store_true",
        help="Versioned JSON output for tools.",
    )


def _output_mode(args: argparse.Namespace) -> str:
    if getattr(args, "json", False):
        return "json"
    if getattr(args, "plain", False):
        return "plain"
    return "text"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="breezy-trace",
        description="Local-first project memory and development intelligence.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--no-intro", action="store_true", help="Skip the animated boot sequence.")
    parser.add_argument(
        "--self-test", dest="self_test", action="store_true", help=argparse.SUPPRESS
    )
    commands = parser.add_subparsers(dest="command")

    config = commands.add_parser("config", help="Configure Breezy Trace settings.")
    config.add_argument("key", nargs="?", help="Setting key to show or configure.")
    config.add_argument(
        "value",
        nargs="?",
        help="New value ('on'/'off' for flags, a theme name for theme, 'default' to reset).",
    )

    register = commands.add_parser(
        "register",
        help="Register a local Git project, or a remote URL for a remote-only project.",
    )
    register.add_argument("path", nargs="?", default=".")
    register.add_argument("--name", help="Optional display name.")

    unregister = commands.add_parser("unregister", help="Unregister a project by name or path.")
    unregister.add_argument("project")

    projects = commands.add_parser("projects", help="List registered projects.")
    _add_output_flags(projects)
    commands.add_parser("home", help="Open the global project dashboard.")

    doctor = commands.add_parser(
        "doctor", help="Check install health and whether agents can reach the data."
    )
    _add_output_flags(doctor)

    update = commands.add_parser(
        "update", help="Upgrade Breezy Trace using the method it was installed with."
    )
    update.add_argument(
        "--check",
        action="store_true",
        help="Ask PyPI once whether a newer version exists, without upgrading.",
    )
    update.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")

    backup = commands.add_parser("backup", help="Create a portable backup of local project data.")
    backup.add_argument(
        "--output", type=Path, help="Backup file path (defaults to app data directory)."
    )

    restore = commands.add_parser("restore", help="Restore project data from a backup.")
    restore.add_argument("backup", type=Path, help="Path to a Breezy Trace .sqlite3 backup.")
    restore.add_argument(
        "--yes", action="store_true", help="Confirm replacing the current local database."
    )
    status = commands.add_parser(
        "status", help="Show read-only Git status for the current project."
    )
    _add_output_flags(status)
    inspect = commands.add_parser(
        "inspect", help="Show detailed read-only Git changes, conflicts, and stashes."
    )
    _add_output_flags(inspect)
    branches = commands.add_parser(
        "branches",
        aliases=["git"],
        help="Show local branches, upstream state, and cached remote commits.",
    )
    _add_output_flags(branches)
    resume = commands.add_parser(
        "resume", help="Show the context needed to resume the current project."
    )
    _add_output_flags(resume)
    handoff = commands.add_parser(
        "handoff", help="Print a Markdown summary to paste into any agent or hand to a teammate."
    )
    handoff.add_argument("--out", type=Path, help="Write the summary to this file instead.")
    context = commands.add_parser(
        "context",
        help="Generate a safe agent context file (curated state, secrets redacted).",
    )
    context.add_argument("--out", type=Path, help="Write the file here instead of printing it.")
    todos = commands.add_parser(
        "todos", help="List TODO/FIXME comments in tracked files, or turn them into tasks."
    )
    todos.add_argument(
        "--import",
        dest="import_tasks",
        action="store_true",
        help="Create a task for each comment that is not already tracked.",
    )
    _add_output_flags(todos)
    open_cmd = commands.add_parser(
        "open", help="Open a folder in Breezy Trace, adding it first if needed (used by Explorer)."
    )
    open_cmd.add_argument("path", nargs="?", type=Path, help="Folder to open (default: here).")
    demo = commands.add_parser(
        "demo", help="Build the packaged demo project and open it in Breezy Trace."
    )
    demo.add_argument(
        "--rebuild",
        action="store_true",
        help="Wipe and recreate the demo workspace and its recorded data.",
    )
    demo.add_argument(
        "--no-open",
        action="store_true",
        help="Only prepare the demo workspace; do not open the app.",
    )
    integrate_cmd = commands.add_parser(
        "integrate", help="Add or remove the Windows Explorer right-click menu entry."
    )
    integrate_cmd.add_argument("action", choices=("install", "uninstall", "status"))
    new = commands.add_parser(
        "new", help="Create a new project: a folder with an empty Git repository, registered."
    )
    new.add_argument("name", help="Project (folder) name.")
    new.add_argument(
        "--in", dest="directory", type=Path, help="Create it inside this folder (default: here)."
    )
    clone = commands.add_parser(
        "clone", help="Clone a GitHub / GitLab / any Git URL and register it."
    )
    clone.add_argument("url", help="Repository URL, e.g. https://github.com/owner/repo.git")
    clone.add_argument(
        "--into", dest="directory", type=Path, help="Clone inside this folder (default: here)."
    )
    standup = commands.add_parser(
        "standup", help="Markdown standup of your commits, finished tasks and what is next."
    )
    standup.add_argument(
        "--days", type=int, default=1, help="Look back this many days (default 1)."
    )
    standup.add_argument(
        "--all-authors", action="store_true", help="Include everyone's commits, not just yours."
    )
    _add_output_flags(standup)
    review = commands.add_parser(
        "review",
        help="Markdown weekly review: focus, decisions, shipped work and what is still open.",
    )
    review.add_argument("--days", type=int, default=7, help="Look back this many days (default 7).")
    review.add_argument(
        "--all-authors", action="store_true", help="Include everyone's commits, not just yours."
    )
    _add_output_flags(review)
    prompt = commands.add_parser(
        "prompt", help="Print the current project's state for a shell prompt (silent elsewhere)."
    )
    prompt.add_argument("--fast", action="store_true", help="Project name and open tasks only.")
    prompt.add_argument("--unicode", action="store_true", help="Use ± ↑ ↓ ✓ ○ instead of ASCII.")
    prompt.add_argument("--init", choices=SHELLS, help="Print setup code for a shell and exit.")
    mcp = commands.add_parser(
        "mcp",
        help="Let AI assistants (Claude, Cursor, Windsurf, OpenCode) read your project memory.",
    )
    mcp.add_argument(
        "--allow-writes",
        action="store_true",
        help="Enable journal write tools (notes, tasks, decisions) for this session.",
    )
    connect = commands.add_parser(
        "connect",
        help="Let an AI assistant (Claude, Cursor, Windsurf, OpenCode) see your project memory.",
    )
    connect.add_argument(
        "client",
        nargs="?",
        help="Client to configure: claude-desktop, claude-code, cursor, windsurf, opencode, "
        "or 'all' for every detected one. Omit to pick interactively.",
    )
    connect.add_argument(
        "--writes",
        action="store_true",
        help="Also allow the assistant to add notes, tasks and decisions.",
    )
    connect.add_argument(
        "--scope",
        choices=("global", "project", "user", "local"),
        default="global",
        help="Where to write: global config (default), this project's .cursor/mcp.json, "
        "or a Claude Code scope (user/local/project).",
    )
    connect.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be written without changing any files.",
    )
    connect.add_argument(
        "--check",
        action="store_true",
        help="Only report which clients are installed and already connected.",
    )

    setup_cmd = commands.add_parser(
        "setup",
        help="Guided first run: project, AI assistant, Git hooks and a health check.",
    )
    setup_cmd.add_argument(
        "--yes",
        action="store_true",
        help="Accept the defaults without prompting (registers the current folder).",
    )
    setup_cmd.add_argument(
        "--connect",
        dest="connect_clients",
        action="append",
        metavar="CLIENT",
        help="Connect this AI client without prompting; repeatable or 'all'.",
    )
    setup_cmd.add_argument(
        "--skip-connect",
        action="store_true",
        help="Do not configure any AI client.",
    )
    setup_cmd.add_argument(
        "--writes",
        action="store_true",
        help="Allow connected assistants to write journal entries.",
    )
    timeline = commands.add_parser(
        "timeline",
        help="Show the append-only event timeline with provenance (M24).",
    )
    timeline.add_argument("--project", help="Only this project (name, id or path).")
    timeline.add_argument(
        "--kind",
        action="append",
        choices=tuple(KIND_GLYPHS),
        help="Only this event kind; repeatable.",
    )
    timeline.add_argument("--source", help="Only events from this source (e.g. git, agent:cursor).")
    timeline.add_argument("--limit", type=int, default=30, help="Max events (default 30).")
    timeline.add_argument("--all", action="store_true", help="Include soft-deleted events.")
    timeline.add_argument("--delete", metavar="EVENT_ID", help="Soft-delete an event, then exit.")
    timeline.add_argument("--restore", metavar="EVENT_ID", help="Restore a soft-deleted event.")
    _add_output_flags(timeline)
    search = commands.add_parser(
        "search", help="Search notes, tasks and decisions across every project."
    )
    search.add_argument("query", nargs="?", help="Text to look for.")
    search.add_argument(
        "--kind",
        action="append",
        choices=("note", "task", "decision"),
        help="Only search this kind; repeatable.",
    )
    search.add_argument("--project", help="Only search one project (name or id).")
    search.add_argument(
        "--rebuild", action="store_true", help="Rebuild the search index, then exit."
    )
    _add_output_flags(search)

    note = commands.add_parser("note", help="Add a note to the current registered project.")
    note.add_argument(
        "title", nargs="?", help="Note title. Omit it to write the note in your editor."
    )
    note.add_argument("--body", default="", help="Note content.")

    edit = commands.add_parser("edit", help="Edit a journal note's title or body.")
    edit.add_argument("note_id")
    edit.add_argument("--title", default=None, help="New note title.")
    edit.add_argument("--body", default=None, help="New note content.")

    pin = commands.add_parser("pin", help="Pin a journal note so it stands out.")
    pin.add_argument("note_id")
    unpin = commands.add_parser("unpin", help="Unpin a journal note.")
    unpin.add_argument("note_id")

    task = commands.add_parser("task", help="Add a task to the current registered project.")
    task.add_argument("title")
    task.add_argument("--details", default="", help="Additional task details.")
    task.add_argument(
        "--priority",
        choices=("high", "normal", "low"),
        default="normal",
        help="Task priority (default: normal).",
    )
    task.add_argument("--due", default=None, help="Due date as YYYY-MM-DD.")

    tasks = commands.add_parser("tasks", help="List tasks for the current registered project.")
    tasks.add_argument("--all", action="store_true", help="Include completed tasks.")
    _add_output_flags(tasks)

    done = commands.add_parser("done", help="Mark a project task as complete.")
    done.add_argument("task_id")

    reopen = commands.add_parser("reopen", help="Move a completed task back to open.")
    reopen.add_argument("task_id")

    journal = commands.add_parser("journal", help="Show recent notes for the current project.")
    _add_output_flags(journal)
    activity = commands.add_parser("activity", help="Scan and review metadata-only file activity.")
    activity_commands = activity.add_subparsers(dest="activity_command", required=True)
    activity_commands.add_parser(
        "scan", help="Take an explicit read-only Git working-tree snapshot."
    )
    activity_log = activity_commands.add_parser(
        "log", help="Show recorded file activity transitions."
    )
    activity_log.add_argument(
        "--limit", type=int, default=30, help="Maximum events to show (1-500)."
    )
    _add_output_flags(activity_log)

    code = commands.add_parser("code", help="Index and search source symbols and imports.")
    code_commands = code.add_subparsers(dest="code_command", required=True)
    code_commands.add_parser(
        "index", help="Explicitly index supported languages from Git-listed files."
    )
    code_search = code_commands.add_parser(
        "search", help="Search indexed symbol names across languages."
    )
    code_search.add_argument("query")
    code_search.add_argument("--limit", type=int, default=50)
    _add_output_flags(code_search)
    calls = code_commands.add_parser(
        "calls", help="Show syntactic Python call sites with explicit uncertainty."
    )
    calls.add_argument("query", nargs="?", help="Filter by caller or callee name.")
    calls.add_argument("--limit", type=int, default=100)
    _add_output_flags(calls)
    languages = code_commands.add_parser(
        "languages", help="Show built-in and optional language support."
    )
    _add_output_flags(languages)
    code_imports = code_commands.add_parser(
        "imports", help="List indexed imports, optionally filtered by module."
    )
    code_imports.add_argument("query", nargs="?")
    code_imports.add_argument("--limit", type=int, default=100)
    _add_output_flags(code_imports)
    impact = code_commands.add_parser(
        "impact", help="Show what depends on an indexed file or symbol."
    )
    impact.add_argument("query", help="File path, module or symbol name.")
    impact.add_argument("--limit", type=int, default=50)
    _add_output_flags(impact)

    map_cmd = commands.add_parser(
        "map", help="Show the project's file and import map (clustered, layered)."
    )
    _add_output_flags(map_cmd)

    test_cmd = commands.add_parser(
        "test", help="Run the project's test suite and review recorded runs."
    )
    test_sub = test_cmd.add_subparsers(dest="test_command", required=True)
    test_run = test_sub.add_parser(
        "run", help="Run pytest and record the outcome (extra args go to pytest)."
    )
    test_run.add_argument(
        "pytest_args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded to pytest (put -- first to be safe).",
    )
    test_last = test_sub.add_parser("last", help="Show the most recent recorded run.")
    _add_output_flags(test_last)
    test_history = test_sub.add_parser("history", help="List recorded test runs.")
    test_history.add_argument("--limit", type=int, default=20)
    _add_output_flags(test_history)

    sessions = commands.add_parser(
        "sessions", help="List detected coding-agent sessions for this project."
    )
    sessions.add_argument(
        "--sync",
        action="store_true",
        help="Discover local Claude Code and OpenCode session metadata first.",
    )
    _add_output_flags(sessions)

    decision = commands.add_parser("decision", help="Record a project decision.")
    decision.add_argument("title")
    decision.add_argument("decision")
    decision.add_argument("--context", default="", help="Context behind the decision.")
    decision.add_argument(
        "--supersedes",
        default=None,
        metavar="ID",
        help="Mark this decision ID as replaced by the new one.",
    )

    decisions = commands.add_parser("decisions", help="List decisions for the current project.")
    decisions.add_argument("--all", action="store_true", help="Include superseded decisions.")
    _add_output_flags(decisions)

    supersede = commands.add_parser("supersede", help="Mark one decision as replaced by another.")
    supersede.add_argument("old_id", help="The decision being replaced.")
    supersede.add_argument("new_id", help="The active decision that replaces it.")

    reinstate = commands.add_parser("reinstate", help="Move a superseded decision back to active.")
    reinstate.add_argument("decision_id")

    focus = commands.add_parser("focus", help="Start, stop and review focus sessions.")
    focus_commands = focus.add_subparsers(dest="focus_command", required=True)
    focus_start = focus_commands.add_parser("start", help="Start a focus session.")
    focus_start.add_argument("--intent", default="", help="What you are heads-down on.")
    focus_start.add_argument("--task", default=None, help="Link an open task ID.")
    focus_commands.add_parser("stop", help="End the open focus session.")
    focus_link = focus_commands.add_parser(
        "link", help="Link commits made during ended focus sessions."
    )
    focus_link.add_argument("--all", action="store_true", help="Include every project.")
    focus_list = focus_commands.add_parser("list", help="List recent focus sessions.")
    focus_list.add_argument("--all", action="store_true", help="Include every project.")
    _add_output_flags(focus_list)

    hooks = commands.add_parser(
        "hooks", help="Install or remove opt-in Git hooks for this project."
    )
    hooks_commands = hooks.add_subparsers(dest="hooks_command", required=True)
    hooks_commands.add_parser("install", help="Write post-commit/post-merge hooks.")
    hooks_commands.add_parser("uninstall", help="Remove Breezy Trace-managed hooks.")
    hooks_commands.add_parser("status", help="Show hook state for this project.")

    hook = commands.add_parser("hook", help="Record a Git hook event (used by installed hooks).")
    hook.add_argument("name", choices=("post-commit", "post-merge"))

    stats = commands.add_parser(
        "stats",
        help="Show estimated token savings recorded by the opt-in usage log.",
    )
    stats.add_argument("--days", type=int, default=None, help="Only count the last N days.")
    stats.add_argument("--project", default=None, help="Limit to one project (name or path).")
    _add_output_flags(stats)

    usage_cmd = commands.add_parser(
        "usage", help="Inspect the local usage log (savings estimates)."
    )
    usage_sub = usage_cmd.add_subparsers(dest="usage_command", required=True)
    usage_status_cmd = usage_sub.add_parser("status", help="Show usage-log state and counts.")
    _add_output_flags(usage_status_cmd)
    usage_sub.add_parser("purge", help="Delete rows past the retention window.")
    usage_export = usage_sub.add_parser("export", help="Dump raw usage-log rows.")
    usage_export.add_argument("--days", type=int, default=None)
    usage_export.add_argument("--project", default=None)
    usage_export.add_argument("--json", action="store_true")
    return parser


def _warn_if_secret(*parts: str) -> None:
    """Warn (never block) when journal text looks like it holds a credential."""
    kinds = find_secrets(" ".join(part for part in parts if part))
    if kinds:
        print(
            "warning: this looks like it contains a credential "
            f"({', '.join(kinds)}). Stored locally only; exports redact secrets "
            "automatically.",
            file=sys.stderr,
        )


def _record_hook_event(registry: ProjectRegistry, hook_name: str) -> None:
    """Append a ``commit``/``merge`` event for the hook that just ran (ADR-007).

    Called by installed Git hooks with the repository as the working
    directory. Silent no-op when the project is unregistered, HEAD is
    unborn, or Git is unavailable.
    """
    project = registry.find_by_path(Path.cwd())
    if project is None:
        return
    head = head_commit(Path.cwd())
    if head is None:
        return
    where = f" on {head['branch']}" if head["branch"] else ""
    if hook_name == "post-commit":
        kind, title = "commit", head["subject"] or f"Commit {head['sha'][:7]}"
        body = f"{head['sha'][:7]}{where}"
    else:
        kind = "merge"
        title = f"Merged into {head['branch']}" if head["branch"] else "Git merge completed"
        body = f"{head['sha'][:7]} · {head['subject']}"
    record_event(
        project.id,
        kind,
        "git",
        title,
        body,
        ref=head["sha"],
        meta={"sha": head["sha"], "branch": head["branch"], "hook": hook_name},
        db_path=registry.db_path,
    )


def _link_focus_commits(db_path: Path, session_id: str) -> int:
    """Best-effort: record commits made during an ended focus session."""
    try:
        return link_session_commits(session_id, commits_between, db_path=db_path)
    except (OSError, sqlite3.Error, ValueError):
        return 0


def _current_project(parser: argparse.ArgumentParser, registry: ProjectRegistry):
    project = registry.find_by_path(Path.cwd())
    if project is None:
        parser.error(
            "The current directory is not a registered Git project. Run: breezy-trace register ."
        )
    return project


def _launch_state(registry: ProjectRegistry) -> tuple[Project | None, Path | None]:
    """What a bare launch should show: the current project, or one lobby hint.

    A folder inside an unregistered repository gets a hint only when that
    repository root is allowed to be a project. Home folders, their parents and
    filesystem roots never qualify, so a stray repository cannot capture them.
    """
    current = Path.cwd()
    project = registry.find_by_path(current)
    if project is not None:
        return project, None
    try:
        root = registry.resolve_git_root(current)
    except ProjectError:
        return None, None
    if project_root_reason(root) is not None:
        return None, None
    return None, root


def _confirm_init(message: str) -> bool:
    if not sys.stdin.isatty():
        return False
    print(message)
    try:
        return input("[y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _open_path(args: argparse.Namespace, registry: ProjectRegistry, target: Path) -> None:
    """Open a folder exactly like ``breezy-trace open`` does."""
    try:
        project = resolve_open_target(registry, target, _confirm_init)
    except ProjectError as error:
        print(f"error: {error}", file=sys.stderr)
        if sys.stdin.isatty():
            with suppress(EOFError):
                input("Press Enter to close. ")
        raise SystemExit(1) from error
    registry.mark_opened(project.id)
    _run_tui(args, project, None)


def _match_project(registry: ProjectRegistry, name: str):
    """Return one project, a list of ambiguous matches, or None.

    An exact case-insensitive name wins; otherwise a unique case-insensitive
    prefix is accepted.
    """
    needle = name.casefold()
    projects = registry.list_projects()
    exact = [project for project in projects if project.name.casefold() == needle]
    if exact:
        return exact[0] if len(exact) == 1 else exact
    prefixed = [project for project in projects if project.name.casefold().startswith(needle)]
    if len(prefixed) == 1:
        return prefixed[0]
    return prefixed or None


def _timeline_project(registry: ProjectRegistry, spec: str):
    """Resolve ``--project`` for timeline: path, id, exact name or unique prefix."""
    project = registry.find_by_path(Path(spec))
    if project is not None:
        return project
    for project in registry.list_projects():
        if project.id == spec:
            return project
    match = _match_project(registry, spec)
    if isinstance(match, list):
        print("Ambiguous project: " + ", ".join(p.name for p in match))
        return None
    if match is None:
        print(f"No registered project matches '{spec}'.")
        return None
    return match


def _command_names(parser: argparse.ArgumentParser) -> set[str]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def _extract_shortcut(
    parser: argparse.ArgumentParser, argv: list[str]
) -> tuple[str | None, list[str]]:
    """Pull one leading non-command word out so argparse can still parse the rest.

    argparse's subparsers reject an unknown first word before ``parse_known_args``
    can put it in the remainder, so shortcut detection happens here. Command names
    always win, and options such as ``--no-intro`` may come first.
    """
    commands = _command_names(parser)
    for index, token in enumerate(argv):
        if token == "--":
            continue
        if token.startswith("-"):
            continue
        if token in commands:
            return None, argv
        return token, [*argv[:index], *argv[index + 1 :]]
    return None, argv


def _open_shortcut(
    parser: argparse.ArgumentParser, args: argparse.Namespace, registry: ProjectRegistry, token: str
) -> None:
    """Open ``breezy-trace .``, ``breezy-trace PATH`` or ``breezy-trace NAME``."""
    candidate = Path(token).expanduser()
    if token in {".", ".."} or candidate.exists():
        if candidate.exists() and not candidate.is_dir():
            parser.error(f"Not a folder: {candidate}")
        _open_path(args, registry, candidate)
        return

    match = _match_project(registry, token)
    if match is None:
        print(f'No registered project matches "{token}". Run: breezy-trace projects')
        raise SystemExit(1)
    if isinstance(match, list):
        print(f'More than one project matches "{token}":')
        for project in match:
            print(f"  {project.name}\n    {project.path}")
        print("Use a longer name or the full path.")
        raise SystemExit(1)
    registry.mark_opened(match.id)
    _run_tui(args, match, None)


def _resume_data(project, registry: ProjectRegistry) -> dict[str, object]:
    """Everything ``resume`` shows, gathered once for text/JSON/plain modes."""
    path = Path(project.path)
    status = inspect_status(path)
    store = JournalStore(registry.db_path)
    sessions = AgentSessionStore(registry.db_path).list_sessions(project, limit=5)
    commits = recent_commits(path, limit=5)
    open_tasks = store.list_tasks(project, status="open")
    git_ok = status.branch != "unknown"
    details = inspect_details(path) if git_ok else {}
    changes_total = changed_files(path, limit=1)[0] if git_ok else 0
    pinned = store.list_entries(project, limit=1, pinned=True)
    next_up = next_up_items(
        ResumeInput(
            name=project.name,
            path=project.path,
            status=status if git_ok else None,
            open_tasks=[
                OpenTask(
                    title=row["title"],
                    created_at=row["created_at"],
                    priority=row["priority"],
                    due=row["due"],
                )
                for row in open_tasks
            ],
            changes_total=changes_total,
            staged=status.staged,
            modified=status.modified,
            untracked=status.untracked,
            conflicts=int(details.get("conflicts", 0)),
            pinned_note_title=pinned[0]["title"] if pinned else None,
        ),
        datetime.now(UTC),
    )
    return {
        "name": project.name,
        "path": project.path,
        "branch": status.branch,
        "summary": status.summary,
        "ahead": status.ahead,
        "behind": status.behind,
        "next_up": [{"title": i.title, "why": i.why, "hint": i.hint} for i in next_up],
        "next_tasks": open_tasks,
        "recent_notes": store.list_entries(project, limit=5),
        "recent_decisions": store.list_decisions(project, limit=3, status="active"),
        "recent_sessions": sessions,
        "recent_commits": commits,
    }


def _print_resume(project, registry: ProjectRegistry) -> None:
    data = _resume_data(project, registry)
    print(f"{data['name']} — {data['path']}")
    print(f"Branch: {data['branch']}")
    print(f"Working tree: {data['summary']}")
    print(f"Remote tracking: ahead {data['ahead']}, behind {data['behind']}")

    next_up = data["next_up"]
    print(f"\nNEXT UP ({len(next_up)})")
    for item in next_up:
        print(f"- {item['title']}")
        print(f"  why: {item['why']}")
    if not next_up:
        print("- Nothing queued.")

    tasks = data["next_tasks"]
    print(f"\nNEXT TASKS ({len(tasks)})")
    for item in tasks[:10]:
        suffix = f" — {item['details']}" if item["details"] else ""
        print(f"- {item['title']}{suffix}")
    if not tasks:
        print("- No open tasks recorded.")

    notes = data["recent_notes"]
    print("\nRECENT NOTES")
    for entry in notes:
        print(f"- {entry['title']}: {entry['body']}" if entry["body"] else f"- {entry['title']}")
    if not notes:
        print("- No notes recorded.")

    decisions = data["recent_decisions"]
    print("\nRECENT DECISIONS")
    for item in decisions:
        print(f"- {item['title']}: {item['decision']}")
    if not decisions:
        print("- No decisions recorded.")

    sessions = data["recent_sessions"]
    print("\nRECENT AGENT SESSIONS")
    for session in sessions:
        print(
            f"- {session['provider']} {session['external_id']} ({format_when(session['started_at'])})"
        )
    if not sessions:
        print("- No sessions indexed. Run: breezy-trace sessions --sync")

    commits = data["recent_commits"]
    print("\nRECENT COMMITS (local history)")
    for commit in commits:
        print(f"- {format_date(commit['date'])} {commit['sha']} {commit['subject']}")
    if not commits:
        print("- No commits available.")


def _emit_resume_modes(project, registry: ProjectRegistry, mode: str) -> None:
    """``resume --json``/``--plain`` from the same gathered data as the text view."""
    data = _resume_data(project, registry)
    if mode == "json":
        emit_json("resume", data)
        return
    emit_kv(
        [
            ("name", data["name"]),
            ("path", data["path"]),
            ("branch", data["branch"]),
            ("summary", data["summary"]),
            ("ahead", data["ahead"]),
            ("behind", data["behind"]),
        ]
    )
    for item in data["next_up"]:
        emit_rows([("next_up", item["title"], item["why"], item["hint"])])
    for item in data["next_tasks"][:10]:
        emit_rows(
            [
                (
                    "task",
                    item["id"],
                    item["title"],
                    item["details"],
                    item["priority"],
                    item["due"] or "",
                )
            ]
        )
    for entry in data["recent_notes"]:
        emit_rows([("note", entry["created_at"], entry["title"], entry["body"])])
    for item in data["recent_decisions"]:
        emit_rows([("decision", item["created_at"], item["title"], item["decision"])])
    for session in data["recent_sessions"]:
        emit_rows(
            [
                (
                    "session",
                    session["provider"],
                    session["external_id"],
                    session["started_at"],
                )
            ]
        )
    for commit in data["recent_commits"]:
        emit_rows([("commit", commit["sha"], commit["date"], commit["subject"])])


def _run_self_test() -> int:
    """Boot the real terminal UI headlessly and exercise its core screens.

    This is used by the frozen binaries: it proves that Textual's data files,
    the theme, the lobby and the help screen all made it into the bundle.
    """

    import asyncio
    import shutil
    import tempfile

    temp_data_dir = Path(tempfile.mkdtemp(prefix="breezy-trace-self-test-"))
    # The first-run tour would cover the lobby and swallow the key presses below.
    (temp_data_dir / "settings.json").write_text('{"tour_done": "on"}', encoding="utf-8")
    previous = os.environ.get("BREEZY_TRACE_DATA_DIR")
    os.environ["BREEZY_TRACE_DATA_DIR"] = str(temp_data_dir)
    try:
        from breezy_trace.ui.app import TraceApp
        from breezy_trace.ui.screens.dialogs import HelpScreen

        async def exercise() -> None:
            app = TraceApp(intro=False)
            async with app.run_test(size=(120, 40)) as pilot:
                for selector in (
                    "#topbar",
                    "#tabs",
                    "#workspace",
                    "#project-list",
                    "#project-table",
                    "#content-panel",
                    "#content",
                ):
                    app.query_one(selector)
                await pilot.press("question_mark")
                await pilot.pause()
                if not isinstance(app.screen, HelpScreen):
                    raise RuntimeError("the help screen did not open")
                app.screen.query_one("#help-dialog")
                app.screen.query_one("#help-body")
                await pilot.press("escape")
                await pilot.pause()
                if isinstance(app.screen, HelpScreen):
                    raise RuntimeError("the help screen did not close")
                await pilot.press("escape")
                await pilot.pause()
                if not app.is_running:
                    raise RuntimeError("the application stopped unexpectedly")

        asyncio.run(exercise())
    except Exception as error:  # noqa: BLE001 - report every self-test failure
        print(f"self-test failed: {error}", file=sys.stderr)
        return 1
    finally:
        if previous is None:
            os.environ.pop("BREEZY_TRACE_DATA_DIR", None)
        else:
            os.environ["BREEZY_TRACE_DATA_DIR"] = previous
        shutil.rmtree(temp_data_dir, ignore_errors=True)

    print("self-test OK")
    return 0


# Read-only commands whose printed answer is a "returned payload" worth
# measuring (ADR-015). Mutations, index/run, config, hooks, connect/setup,
# update, doctor and backup/restore are work, not answers — never logged.
_USAGE_COMMANDS = frozenset(
    {
        "resume",
        "status",
        "inspect",
        "branches",
        "git",
        "journal",
        "tasks",
        "decisions",
        "timeline",
        "search",
        "sessions",
        "activity",
        "code",
        "map",
        "test",
        "standup",
        "review",
        "handoff",
        "context",
        "todos",
        "projects",
        "focus",
    }
)

_USAGE_SESSION: dict = {}


class _CountingWriter:
    """Proxy for ``sys.stdout`` that tees output and measures its size."""

    def __init__(self, wrapped) -> None:
        self._wrapped = wrapped
        self._buffer = io.StringIO()

    def write(self, text: str) -> int:
        self._buffer.write(text)
        return self._wrapped.write(text)

    def flush(self) -> None:
        self._wrapped.flush()

    def __getattr__(self, name: str):
        return getattr(self._wrapped, name)


def _usage_excluded(args: argparse.Namespace) -> bool:
    """Subcommands that mutate state are work, not answers (ADR-015)."""
    if args.command == "code" and getattr(args, "code_command", None) == "index":
        return True
    if args.command == "test" and getattr(args, "test_command", None) == "run":
        return True
    if args.command == "focus" and getattr(args, "focus_command", None) != "list":
        return True
    return bool(args.command == "sessions" and getattr(args, "sync", False))


def _usage_detail(args: argparse.Namespace) -> str | None:
    """The queried symbol/path for ``usage_log_detail`` rows, if any."""
    for attr in ("query", "symbol", "path", "task", "name"):
        value = getattr(args, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return None


def _run_usage_command(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
    shortcut,
    remainder: list[str],
) -> None:
    """Dispatch a read command while measuring what it prints (ADR-015)."""
    from breezy_trace.services import usage as usage_svc

    registry = ProjectRegistry()
    project = registry.find_by_path(Path.cwd())
    writer = _CountingWriter(sys.stdout)
    sys.stdout = writer
    try:
        _main_dispatch(parser, args, shortcut, remainder)
    finally:
        sys.stdout = writer._wrapped
    usage_svc.record_usage(
        registry.db_path,
        project=project,
        session=_USAGE_SESSION,
        source="human:cli",
        channel="cli",
        name=str(args.command),
        payload_text=writer._buffer.getvalue(),
        detail=_usage_detail(args),
    )


def main() -> None:
    utf8_stdio()
    parser = build_parser()
    shortcut, argv = _extract_shortcut(parser, sys.argv[1:])
    args, remainder = parser.parse_known_args(argv)

    if args.self_test:
        raise SystemExit(_run_self_test())

    if args.command in _USAGE_COMMANDS and not _usage_excluded(args):
        _run_usage_command(parser, args, shortcut, remainder)
        return

    _main_dispatch(parser, args, shortcut, remainder)


def _main_dispatch(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
    shortcut,
    remainder: list[str],
) -> None:
    # --- config command ---
    if args.command == "config":
        from breezy_trace.services.settings import (
            effective_setting,
            save_setting,
            settings_report,
            spec_for,
            unset_setting,
        )

        if not args.key:
            for spec, value, _overridden in settings_report():
                print(f"{spec.key}: {value}")
            return
        spec = spec_for(args.key)
        if spec is None:
            parser.error(f"Unknown setting '{args.key}'. Run 'breezy-trace config' to list them.")
        if args.value is None:
            current = effective_setting(args.key)
            print(f"{spec.key}: {current}")
            print(f"  default: {spec.default}, kind: {spec.kind}, section: {spec.section}")
            print(f"  {spec.description}")
            return
        if args.value == "default":
            unset_setting(args.key)
            print(f"Reset {args.key} to its default ({spec.default}).")
            return
        if spec.key == "theme":
            # Theme names live in the UI layer; validate membership here where
            # both layers are allowed to meet.
            from breezy_trace.ui.theme import THEMES

            if args.value not in THEMES:
                parser.error(f"Unknown theme '{args.value}'. Choose from: {', '.join(THEMES)}.")
        try:
            save_setting(args.key, args.value)
        except ValueError as error:
            parser.error(str(error))
        print(f"Set {args.key} to {args.value}.")
        return

    if args.command == "update":
        if remainder:
            parser.error(f"Unrecognized arguments: {' '.join(remainder)}")
        from breezy_trace.services import updater

        raise SystemExit(updater.run_update(check=args.check, assume_yes=args.yes))

    if args.command == "doctor":
        if remainder:
            parser.error(f"Unrecognized arguments: {' '.join(remainder)}")
        from breezy_trace.services.doctor import render, run_doctor

        checks = run_doctor()
        failures = sum(1 for c in checks if c.status == "fail")
        mode = _output_mode(args)
        if mode == "json":
            emit_json(
                "doctor",
                [{"name": c.name, "status": c.status, "detail": c.detail} for c in checks],
            )
        elif mode == "plain":
            emit_rows((c.name, c.status, c.detail) for c in checks)
        else:
            print(render(checks))
            if failures:
                print(f"\n{failures} check(s) failed.")
        if failures:
            raise SystemExit(1)
        return

    registry = ProjectRegistry()

    if shortcut is not None:
        if args.command is not None or remainder:
            parser.error(f"Unrecognized arguments: {' '.join([shortcut, *remainder])}")
        _open_shortcut(parser, args, registry, shortcut)
        return

    if args.command == "hook":
        # Internal: invoked by installed Git hooks. Observers only — every
        # failure path exits quietly so Git is never blocked (ADR-007).
        with suppress(Exception):
            _record_hook_event(registry, args.name)
        return

    if args.command in {
        "note",
        "edit",
        "pin",
        "unpin",
        "task",
        "tasks",
        "done",
        "reopen",
        "journal",
        "decision",
        "decisions",
        "supersede",
        "reinstate",
        "sessions",
        "activity",
        "code",
        "map",
        "test",
        "handoff",
        "context",
        "todos",
        "focus",
        "hooks",
    }:
        project = _current_project(parser, registry)
        store = JournalStore(registry.db_path)
        try:
            if args.command == "code":
                if project.is_remote and args.code_command != "languages":
                    parser.error(
                        "Remote-only projects have no local source to index "
                        "(ADR-010). Clone the repository to use code tools."
                    )
                code_index = PythonCodeIndex(registry.db_path)
                if args.code_command == "index":
                    summary = code_index.index(project)
                    print(
                        f"Python: {summary['files_indexed']} indexed, "
                        f"{summary['files_unchanged']} unchanged, "
                        f"{summary['syntax_errors']} syntax errors, "
                        f"{summary['files_skipped']} skipped."
                    )
                    if TreeSitterCodeIndex.available():
                        polyglot = TreeSitterCodeIndex(registry.db_path).index(project)
                        print(
                            f"Tree-sitter: {polyglot['files_indexed']} indexed, "
                            f"{polyglot['files_unchanged']} unchanged, "
                            f"{polyglot['syntax_errors']} syntax errors, "
                            f"{polyglot['files_skipped']} skipped, "
                            f"{polyglot['stale_files_removed']} stale files removed."
                        )
                    else:
                        from breezy_trace.services.updater import code_extra_hint

                        print(f"Other languages not indexed. {code_extra_hint().capitalize()}.")
                elif args.code_command == "calls":
                    records = PythonCallGraph().scan(project, query=args.query, limit=args.limit)
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json("code-calls", records)
                    elif mode == "plain":
                        emit_rows(
                            (
                                item["path"],
                                item["line"],
                                item["caller"],
                                item["callee"],
                                item["resolution"],
                            )
                            for item in records
                        )
                    else:
                        if not records:
                            print("No Python call sites found.")
                        for item in records:
                            print(
                                f"{item['path']}:{item['line']}  {item['caller']} -> {item['callee']} [{item['resolution']}]"
                            )
                        print(
                            "Note: call sites are syntactic observations; targets are not resolved."
                        )
                elif args.code_command == "languages":
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json(
                            "code-languages",
                            {
                                "built_in": ["Python"],
                                "tree_sitter": {
                                    language: sorted(extensions)
                                    for language, extensions in LANGUAGE_EXTENSIONS.items()
                                },
                                "tree_sitter_installed": TreeSitterCodeIndex.available(),
                            },
                        )
                    elif mode == "plain":
                        emit_rows([("built_in", "Python")])
                        for language, extensions in LANGUAGE_EXTENSIONS.items():
                            emit_rows([("tree_sitter", language, ",".join(sorted(extensions)))])
                        emit_rows(
                            [
                                (
                                    "tree_sitter_installed",
                                    "true" if TreeSitterCodeIndex.available() else "false",
                                )
                            ]
                        )
                    else:
                        print("Built-in: Python")
                        print("Optional Tree-sitter languages:")
                        for language, extensions in LANGUAGE_EXTENSIONS.items():
                            print(f"- {language}: {', '.join(sorted(extensions))}")
                        tree_sitter = TreeSitterCodeIndex.available()
                        print(
                            "Tree-sitter package: "
                            + ("installed" if tree_sitter else "not installed")
                        )
                        if not tree_sitter:
                            from breezy_trace.services.updater import code_extra_hint

                            print(code_extra_hint().capitalize() + ".")
                elif args.code_command == "search":
                    results = code_index.search(project, args.query, args.limit)
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json("code-search", results)
                    elif mode == "plain":
                        emit_rows(
                            (
                                item["path"],
                                item["line"],
                                item["kind"],
                                item["qualified_name"],
                                item.get("language", "python"),
                            )
                            for item in results
                        )
                    else:
                        if not results:
                            print("No matching symbols. Run: breezy-trace code index")
                        for item in results:
                            print(
                                f"{item['path']}:{item['line']}  "
                                f"{item['kind']:<16} {item['qualified_name']} [{item.get('language', 'python')}]"
                            )
                elif args.code_command == "imports":
                    results = code_index.imports(project, args.query, args.limit)
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json("code-imports", results)
                    elif mode == "plain":
                        emit_rows(
                            (
                                item["path"],
                                item["line"],
                                item["module"],
                                item.get("language", "python"),
                            )
                            for item in results
                        )
                    else:
                        if not results:
                            print("No matching imports. Run: breezy-trace code index")
                        for item in results:
                            print(
                                f"{item['path']}:{item['line']}  "
                                f"{item['module']} [{item.get('language', 'python')}]"
                            )
                elif args.code_command == "impact":
                    report = CodeImpact(registry.db_path).impact(
                        project, args.query, limit=args.limit
                    )
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json("code-impact", report)
                    elif mode == "plain":
                        for item in report["files"]:
                            emit_rows(
                                [
                                    ("file", item["path"], item["language"]),
                                    *(
                                        ("symbol", item["path"], symbol["qualified_name"])
                                        for symbol in item["symbols"]
                                    ),
                                    *(
                                        ("imports", item["path"], edge["module"])
                                        for edge in item["imports"]
                                    ),
                                    *(
                                        ("depended_on_by", edge["path"], item["path"])
                                        for edge in item["depended_on_by"]
                                    ),
                                ]
                            )
                        for symbol in report["symbols"]:
                            emit_rows(
                                [
                                    (
                                        "symbol",
                                        symbol["path"],
                                        symbol["qualified_name"],
                                        symbol["kind"],
                                    ),
                                    *(
                                        ("call_site", site["path"], site["caller"], site["callee"])
                                        for site in symbol["call_sites"]
                                    ),
                                ]
                            )
                    else:
                        if not report["files"] and not report["symbols"]:
                            print(f"No impact data for {args.query!r}.")
                        for item in report["files"]:
                            print(f"{item['path']} [{item['language']}]")
                            if item["symbols"]:
                                print("  defines:")
                                for symbol in item["symbols"]:
                                    print(
                                        f"    {symbol['line']}  {symbol['kind']:<12} "
                                        f"{symbol['qualified_name']}"
                                    )
                            if item["imports"]:
                                print("  imports:")
                                for edge in item["imports"]:
                                    print(f"    {edge['module']}")
                            if item["depended_on_by"]:
                                print("  depended on by:")
                                for edge in item["depended_on_by"]:
                                    print(f"    {edge['path']}  ({edge['module']})")
                        for symbol in report["symbols"]:
                            print(
                                f"{symbol['path']}:{symbol['line']}  "
                                f"{symbol['kind']:<12} {symbol['qualified_name']} "
                                f"[{symbol.get('language', 'python')}]"
                            )
                            for site in symbol["call_sites"]:
                                print(
                                    f"    called at {site['path']}:{site['line']}  "
                                    f"{site['caller']} -> {site['callee']}"
                                )
                        for note in report["notes"]:
                            print(note)
                        print(
                            "Note: call sites are syntactic observations; targets are not resolved."
                        )
                return
            if args.command == "map":
                if project.is_remote:
                    parser.error(
                        "Remote-only projects have no local source to map "
                        "(ADR-010). Clone the repository first."
                    )
                try:
                    model = build_map(registry.db_path, project)
                except ValueError as error:
                    parser.error(str(error))
                mode = _output_mode(args)
                if mode == "json":
                    emit_json("map", model)
                elif mode == "plain":
                    emit_kv(
                        [
                            ("project", project.name),
                            ("indexed_at", model.indexed_at or ""),
                            ("files", len(model.nodes)),
                            ("edges", len(model.edges)),
                            ("clusters", len(model.clusters)),
                            ("unresolved_imports", len(model.unresolved_imports)),
                            (
                                "estimated_tokens",
                                sum(node.estimated_tokens for node in model.nodes),
                            ),
                        ]
                    )
                    for cluster in model.clusters:
                        emit_rows(
                            [
                                (
                                    "cluster",
                                    cluster.id,
                                    cluster.layer,
                                    cluster.node_count,
                                    cluster.internal_edges,
                                    cluster.crossing_edges,
                                )
                            ]
                        )
                    for node in model.nodes:
                        flags = ",".join(
                            flag
                            for flag, on in (
                                ("changed", node.changed_recently),
                                ("cycle", node.in_cycle),
                                ("stale", node.stale),
                                ("failed", node.failed),
                            )
                            if on
                        )
                        emit_rows(
                            [
                                (
                                    "file",
                                    node.path,
                                    node.language,
                                    node.layer,
                                    node.symbol_count,
                                    node.import_count,
                                    node.estimated_tokens,
                                    flags,
                                )
                            ]
                        )
                else:
                    if not model.nodes:
                        print(f"No indexed files for {project.name}.")
                    else:
                        print(
                            f"{project.name}: {len(model.nodes)} files, "
                            f"{len(model.edges)} import edges, "
                            f"{len(model.clusters)} clusters"
                            + (f", indexed {model.indexed_at}" if model.indexed_at else "")
                        )
                        for cluster in model.clusters:
                            markers = "".join(
                                mark
                                for mark, on in (
                                    (" *", cluster.changed_recently),
                                    (" C", cluster.in_cycle),
                                )
                                if on
                            )
                            print(
                                f"  L{cluster.layer} {cluster.id}/ "
                                f"{cluster.node_count} files, "
                                f"{cluster.internal_edges} internal + "
                                f"{cluster.crossing_edges} crossing edges{markers}"
                            )
                        if model.unresolved_imports:
                            shown = ", ".join(model.unresolved_imports[:10])
                            extra = (
                                f" +{len(model.unresolved_imports) - 10} more"
                                if len(model.unresolved_imports) > 10
                                else ""
                            )
                            print(
                                f"Outside this map: {shown}{extra} (unresolved imports, not drawn)"
                            )
                        for note in model.notes:
                            print(note)
                return
            if args.command == "test":
                test_store = TestRunStore(registry.db_path)
                if args.test_command == "run":
                    pytest_args = tuple(arg for arg in args.pytest_args if arg != "--")
                    try:
                        result = run_project_tests(registry.db_path, project, pytest_args)
                    except ValueError as error:
                        parser.error(str(error))
                    counts = ", ".join(
                        f"{result[key]} {label}"
                        for key, label in (
                            ("passed", "passed"),
                            ("failed", "failed"),
                            ("errors", "errors"),
                            ("skipped", "skipped"),
                        )
                        if result.get(key) is not None
                    )
                    outcome = "passed" if result["exit_code"] == 0 else "failed"
                    if result["timed_out"]:
                        outcome = "timed out"
                    print(
                        f"{result['command']}: {outcome}"
                        + (f" ({counts})" if counts else "")
                        + f" in {result['duration_seconds']:.1f}s"
                    )
                    if result["timed_out"]:
                        print("Run exceeded the timeout and was stopped.")
                    if result["output_tail"]:
                        print("--- pytest output (tail) ---")
                        print(result["output_tail"])
                    print(f"Recorded as {result['run_id']}.")
                else:
                    rows = (
                        [test_store.latest(project)]
                        if args.test_command == "last"
                        else test_store.recent(project, limit=args.limit)
                    )
                    rows = [row for row in rows if row]
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json(
                            "test-runs",
                            rows if args.test_command == "history" else (rows[0] if rows else None),
                        )
                    elif mode == "plain":
                        emit_rows(
                            (
                                row["finished_at"],
                                row["command"],
                                row["exit_code"],
                                row.get("passed"),
                                row.get("failed"),
                                row.get("skipped"),
                                row.get("errors"),
                                row.get("duration_seconds"),
                            )
                            for row in rows
                        )
                    else:
                        if not rows:
                            print("No test runs recorded yet. Run: breezy-trace test run")
                        for row in rows:
                            print(summarize(row))
                return
            if args.command == "activity":
                activity_store = FileActivityStore(registry.db_path)
                if args.activity_command == "scan":
                    summary = activity_store.scan(project)
                    print(
                        f"Scanned Git working tree: {summary['paths']} changed paths; "
                        f"{summary['events_created']} new activity events."
                    )
                elif args.activity_command == "log":
                    records = activity_store.list_events(project, args.limit)
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json("activity-log", records)
                    elif mode == "plain":
                        emit_rows(
                            (
                                record["observed_at"],
                                record["event_type"],
                                record["path"],
                            )
                            for record in records
                        )
                    else:
                        if not records:
                            print("No file activity recorded. Run: breezy-trace activity scan")
                        for record in records:
                            print(
                                f"{format_when(record['observed_at'])}  "
                                f"{record['event_type']:<20} {record['path']}"
                            )
                return
            if args.command == "note":
                title, body = args.title, args.body
                if not title:
                    try:
                        title, body = parse_note_text(edit_text(NOTE_TEMPLATE))
                    except EditorError as error:
                        print(f"error: {error}", file=sys.stderr)
                        raise SystemExit(1) from error
                    if not title:
                        print("Nothing written; note cancelled.")
                        return
                store.add_note(project, title, body)
                print(f"Saved note: {title}")
                _warn_if_secret(title, body)
            elif args.command == "edit":
                if args.title is None and args.body is None:
                    parser.error("edit needs --title and/or --body.")
                if store.update_note(project, args.note_id, title=args.title, body=args.body):
                    print("Note updated.")
                    _warn_if_secret(args.title or "", args.body or "")
                else:
                    print("No note matched that ID.", file=sys.stderr)
                    raise SystemExit(1)
            elif args.command in {"pin", "unpin"}:
                pinned = args.command == "pin"
                if store.set_note_pinned(project, args.note_id, pinned):
                    print("Note pinned." if pinned else "Note unpinned.")
                else:
                    print("No note matched that ID.", file=sys.stderr)
                    raise SystemExit(1)
            elif args.command == "todos":
                mode = _output_mode(args)
                if args.import_tasks:
                    if mode != "text":
                        parser.error("--plain/--json only apply when listing TODOs.")
                    print(import_todos(registry.db_path, project))
                else:
                    found = find_todos(Path(project.path))
                    if mode == "json":
                        emit_json(
                            "todos",
                            [
                                {"path": name, "line": line, "text": text}
                                for name, line, text in found
                            ],
                        )
                    elif mode == "plain":
                        emit_rows(found)
                    else:
                        for name, line, text in found:
                            print(f"{name}:{line}  {text}")
                        print(f"{len(found)} TODO/FIXME comment{'s' if len(found) != 1 else ''}.")
            elif args.command == "task":
                task_id = store.add_task(
                    project,
                    args.title,
                    args.details,
                    priority=args.priority,
                    due=args.due,
                )
                print(f"Added task: {args.title} ({task_id})")
                _warn_if_secret(args.title, args.details)
            elif args.command == "tasks":
                items = store.list_tasks(project, None if args.all else "open")
                mode = _output_mode(args)
                if mode == "json":
                    emit_json("tasks", items)
                elif mode == "plain":
                    emit_rows(
                        (
                            item["status"],
                            item["id"],
                            item["title"],
                            item["details"],
                            item["priority"],
                            item["due"] or "",
                            item["origin"],
                        )
                        for item in items
                    )
                else:
                    today = date.today().isoformat()
                    for item in items:
                        marker = "x" if item["status"] == "done" else " "
                        suffix = ""
                        if item["priority"] != "normal":
                            suffix += f"  · {item['priority']}"
                        if item["due"]:
                            label = (
                                f"OVERDUE {item['due']}"
                                if item["due"] < today
                                else f"due {item['due']}"
                            )
                            suffix += f"  · {label}"
                        if item["origin"] == "todo":
                            suffix += "  · from TODO"
                        print(f"[{marker}] {item['title']}  ({item['id']}){suffix}")
            elif args.command == "done":
                if store.complete_task(project, args.task_id):
                    print("Task marked complete.")
                else:
                    print("No open task matched that ID.", file=sys.stderr)
                    raise SystemExit(1)
            elif args.command == "reopen":
                if store.reopen_task(project, args.task_id):
                    print("Task reopened.")
                else:
                    print("No completed task matched that ID.", file=sys.stderr)
                    raise SystemExit(1)
            elif args.command == "sessions":
                session_store = AgentSessionStore(registry.db_path)
                synced = None
                if args.sync:
                    synced = session_store.sync(project)
                records = session_store.list_sessions(project)
                mode = _output_mode(args)
                if mode == "json":
                    emit_json("sessions", {"synced": synced, "sessions": records})
                elif mode == "plain":
                    if synced is not None:
                        emit_rows([("synced", synced)])
                    emit_rows(
                        (
                            record["provider"],
                            record["external_id"],
                            record["started_at"],
                        )
                        for record in records
                    )
                else:
                    if args.sync:
                        print(
                            f"Scanned local agent indexes; {synced} session records inserted or refreshed."
                        )
                    if not records:
                        print("No agent sessions found. Run: breezy-trace sessions --sync")
                    for record in records:
                        print(
                            f"- {record['provider']}  {record['external_id']}  "
                            f"{format_when(record['started_at'])}"
                        )
                        metadata = record["metadata"]
                        if metadata.get("git_branch"):
                            print(f"  Branch: {metadata['git_branch']}")
                        if metadata.get("message_count") is not None:
                            print(f"  Messages: {metadata['message_count']}")
            elif args.command == "journal":
                entries = store.list_entries(project)
                mode = _output_mode(args)
                if mode == "json":
                    emit_json("journal", entries)
                elif mode == "plain":
                    emit_rows(
                        (
                            entry["created_at"],
                            entry["id"],
                            entry["title"],
                            entry["body"],
                            "pinned" if entry["pinned"] else "",
                        )
                        for entry in entries
                    )
                else:
                    if not entries:
                        print('No journal entries yet. Add one with: breezy-trace note "Title"')
                    for entry in entries:
                        marker = " [pinned]" if entry["pinned"] else ""
                        print(
                            f"{format_when(entry['created_at'])}  "
                            f"{entry['title']}  ({entry['id']}){marker}"
                        )
                        if entry["body"]:
                            print(f"  {entry['body']}")
            elif args.command == "decision":
                store.add_decision(
                    project,
                    args.title,
                    args.decision,
                    args.context,
                    supersedes=args.supersedes,
                )
                suffix = " (supersedes an earlier decision)" if args.supersedes else ""
                print(f"Recorded decision: {args.title}{suffix}")
                _warn_if_secret(args.title, args.decision, args.context)
            elif args.command == "decisions":
                items = store.list_decisions(project, status=None if args.all else "active")
                mode = _output_mode(args)
                if mode == "json":
                    emit_json("decisions", items)
                elif mode == "plain":
                    emit_rows(
                        (
                            item["status"],
                            item["id"],
                            item["title"],
                            item["decision"],
                            item["context"],
                            item["created_at"],
                            item["superseded_at"] or "",
                        )
                        for item in items
                    )
                else:
                    for item in items:
                        marker = "x" if item["status"] == "superseded" else " "
                        suffix = ""
                        if item["status"] == "superseded":
                            suffix = f"  · superseded {format_when(item['superseded_at'])}"
                        print(f"[{marker}] {item['title']}: {item['decision']}{suffix}")
            elif args.command == "supersede":
                if store.supersede_decision(project, args.old_id, args.new_id):
                    print("Decision marked as superseded.")
                else:
                    print(
                        "No match — both IDs must be active decisions in this project.",
                        file=sys.stderr,
                    )
                    raise SystemExit(1)
            elif args.command == "reinstate":
                if store.reinstate_decision(project, args.decision_id):
                    print("Decision reinstated.")
                else:
                    print("No superseded decision matched that ID.", file=sys.stderr)
                    raise SystemExit(1)
            elif args.command == "focus":
                if args.focus_command == "start":
                    try:
                        session_id = start_focus(
                            project.id,
                            intent=args.intent,
                            task_id=args.task,
                            db_path=registry.db_path,
                            source="human:cli",
                        )
                    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                        parser.error(str(error))
                    label = args.intent.strip() or "Focus session"
                    print(f"Focus session started: {label} ({session_id[:8]})")
                elif args.focus_command == "stop":
                    try:
                        session_id = end_focus(db_path=registry.db_path, source="human:cli")
                    except (OSError, sqlite3.Error, RuntimeError) as error:
                        parser.error(str(error))
                    if session_id is None:
                        print("No focus session is open.")
                    else:
                        linked = _link_focus_commits(registry.db_path, session_id)
                        suffix = (
                            f" Linked {linked} commit{'s' if linked != 1 else ''}."
                            if linked
                            else ""
                        )
                        print(f"Focus session ended.{suffix}")
                elif args.focus_command == "link":
                    try:
                        sessions = list_focus(
                            "" if args.all else project.id,
                            limit=100,
                            db_path=registry.db_path,
                        )
                    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                        parser.error(str(error))
                    linked = 0
                    for row in sessions:
                        if row["ended_at_utc"] is not None:
                            linked += _link_focus_commits(registry.db_path, row["id"])
                    noun = "commit" if linked == 1 else "commits"
                    print(f"Linked {linked} {noun} across {len(sessions)} session(s).")
                else:
                    try:
                        rows = list_focus("" if args.all else project.id, db_path=registry.db_path)
                    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                        parser.error(str(error))
                    mode = _output_mode(args)
                    if mode == "json":
                        emit_json("focus", rows)
                    elif mode == "plain":
                        emit_rows(
                            (
                                row["project_id"],
                                row["intent"],
                                row["started_at_utc"],
                                row["ended_at_utc"] or "open",
                                row["commit_count"],
                            )
                            for row in rows
                        )
                    else:
                        if not rows:
                            print("No focus sessions yet. Start one with: breezy-trace focus start")
                        for row in rows:
                            state = "open" if row["ended_at_utc"] is None else "ended"
                            label = row["intent"] or "Focus session"
                            commits = (
                                f" · {row['commit_count']} commit"
                                f"{'s' if row['commit_count'] != 1 else ''}"
                                if row["ended_at_utc"] is not None and row["commit_count"]
                                else ""
                            )
                            print(
                                f"{format_when(row['started_at_utc'])}  "
                                f"{label}  [{state}{commits}]  {row['id'][:8]}"
                            )
            elif args.command == "hooks":
                hooks_path = hooks_dir(Path(project.path))
                if hooks_path is None:
                    parser.error("Could not locate this repository's hooks directory.")
                if args.hooks_command == "install":
                    results = install_hooks(hooks_path)
                    installed = [name for name, state in results.items() if state == "installed"]
                    foreign = [name for name, state in results.items() if state == "foreign"]
                    if installed:
                        print(f"Installed hooks: {', '.join(installed)}.")
                    for name in foreign:
                        print(
                            f"Skipped {name}: a non-Breezy Trace hook already exists "
                            "there; chain it manually if you want both.",
                            file=sys.stderr,
                        )
                    if not installed and not foreign:
                        print("Hooks are already installed.")
                elif args.hooks_command == "uninstall":
                    removed = uninstall_hooks(hooks_path)
                    print(
                        f"Removed hooks: {', '.join(removed)}."
                        if removed
                        else "No Breezy Trace hooks were installed."
                    )
                else:
                    for name in MANAGED_HOOKS:
                        state = hook_status(hooks_path, name)
                        label = {
                            "ours": "installed",
                            "foreign": "foreign hook present",
                            "missing": "not installed",
                        }[state]
                        print(f"{name}: {label}")
            elif args.command == "handoff":
                text = build_handoff(registry.db_path, project)
                if args.out:
                    args.out.write_text(text, encoding="utf-8")
                    print(f"Wrote {args.out}")
                else:
                    print(text, end="")
            elif args.command == "context":
                text = build_context(registry.db_path, project)
                if args.out:
                    args.out.write_text(text, encoding="utf-8")
                    print(f"Wrote {args.out}")
                else:
                    print(text, end="")
        except (ValueError, RuntimeError) as error:
            parser.error(str(error))
        return

    if args.command == "integrate":
        try:
            import winreg
        except ImportError:
            print("Explorer integration is only available on Windows.", file=sys.stderr)
            raise SystemExit(1) from None
        if args.action == "install":
            for command in integrate.install(winreg):
                print(f"Registered: {command}")
            print("Right-click a folder in Explorer and choose 'Open with Breezy Trace'.")
            print(
                "(Windows 11: under 'Show more options'.) Re-run this if you move or recreate "
                "the Python environment."
            )
        elif args.action == "uninstall":
            print(f"Removed {integrate.uninstall(winreg)} registry entries.")
        else:
            current = integrate.installed_command(winreg)
            print(f"Installed: {current}" if current else "Not installed.")
        return

    if args.command == "open":
        _open_path(args, registry, args.path or Path.cwd())
        return

    if args.command == "demo":
        from breezy_trace.services.demo import ensure_demo

        try:
            project, created = ensure_demo(registry, rebuild=args.rebuild)
        except (ProjectError, OSError) as error:
            parser.error(str(error))
        if created:
            print(f"Demo workspace ready: {project.path}")
        if args.no_open:
            return
        registry.mark_opened(project.id)
        _run_tui(args, project, None)
        return

    if args.command in ("new", "clone"):
        try:
            if args.command == "new":
                created = create_project(registry, args.directory or Path.cwd(), args.name)
            else:
                created = clone_project(registry, args.url, args.directory or Path.cwd())
        except ProjectError as error:
            print(f"error: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        print(f"Registered {created.name} at {created.path}")
        return

    if args.command == "prompt":
        if args.init:
            print(SNIPPETS[args.init], end="")
            return
        ascii_only = not args.unicode or basic_glyphs()
        try:
            segment = prompt_segment(registry, Path.cwd(), ascii_only=ascii_only, fast=args.fast)
        except Exception:  # noqa: BLE001  a prompt must never print a traceback
            return
        if segment:
            _stdout_text(segment)
        return

    if args.command == "standup":
        days = max(1, args.days)
        since = datetime.now(UTC) - timedelta(days=days)
        report = collect_standup(
            registry.db_path, registry.list_projects(), since, mine_only=not args.all_authors
        )
        mode = _output_mode(args)
        if mode == "json":
            emit_json(
                "standup",
                {
                    "days": days,
                    "window": "last 24 hours" if days == 1 else f"last {days} days",
                    "projects": [
                        {
                            "name": entry.name,
                            "commits": [
                                {"sha": sha, "date": day, "subject": subject}
                                for sha, day, subject in entry.commits
                            ],
                            "done": entry.done,
                            "next_up": entry.next_up,
                            "notes": entry.notes,
                            "decisions": [
                                {"title": title, "decision": decision}
                                for title, decision in entry.decisions
                            ],
                        }
                        for entry in report
                    ],
                },
            )
        elif mode == "plain":
            for entry in report:
                for sha, day, subject in entry.commits:
                    emit_rows([("commit", entry.name, sha, day, subject)])
                for title in entry.done:
                    emit_rows([("done", entry.name, title)])
                for title, decision in entry.decisions:
                    emit_rows([("decision", entry.name, title, decision)])
                for title in entry.notes:
                    emit_rows([("note", entry.name, title)])
                for title in entry.next_up:
                    emit_rows([("next", entry.name, title)])
        else:
            print(format_standup(report, days), end="")
        return

    if args.command == "review":
        days = max(1, args.days)
        since = datetime.now(UTC) - timedelta(days=days)
        report = collect_review(
            registry.db_path,
            registry.list_projects(),
            since,
            mine_only=not args.all_authors,
        )
        mode = _output_mode(args)
        if mode == "json":
            emit_json(
                "review",
                {
                    "days": days,
                    "window": "last 24 hours" if days == 1 else f"last {days} days",
                    "projects": [
                        {
                            "name": entry.name,
                            "commits": [
                                {"sha": sha, "date": day, "subject": subject}
                                for sha, day, subject in entry.commits
                            ],
                            "focus": [
                                {
                                    "intent": session.intent,
                                    "started_at": session.started_at,
                                    "ended_at": session.ended_at,
                                    "minutes": session.minutes,
                                    "commit_count": session.commit_count,
                                }
                                for session in entry.focus
                            ],
                            "decisions": [
                                {"title": title, "decision": decision}
                                for title, decision in entry.decisions
                            ],
                            "superseded": entry.superseded,
                            "done": entry.done,
                            "notes": entry.notes,
                            "carry_over": [
                                {"title": title, "why": why} for title, why in entry.carry_over
                            ],
                        }
                        for entry in report
                    ],
                },
            )
        elif mode == "plain":
            for entry in report:
                for session in entry.focus:
                    emit_rows(
                        [
                            (
                                "focus",
                                entry.name,
                                session.intent,
                                session.started_at,
                                session.ended_at or "",
                                session.commit_count,
                            )
                        ]
                    )
                for title, decision in entry.decisions:
                    emit_rows([("decision", entry.name, title, decision)])
                for title in entry.superseded:
                    emit_rows([("superseded", entry.name, title)])
                for title in entry.done:
                    emit_rows([("done", entry.name, title)])
                for title in entry.notes:
                    emit_rows([("note", entry.name, title)])
                for title, why in entry.carry_over:
                    emit_rows([("carry_over", entry.name, title, why)])
                for sha, day, subject in entry.commits:
                    emit_rows([("commit", entry.name, sha, day, subject)])
        else:
            print(format_review(report, days), end="")
        return

    if args.command == "connect":
        if remainder:
            parser.error(f"Unrecognized arguments: {' '.join(remainder)}")
        from breezy_trace.services import connect as connect_service

        statuses = connect_service.list_clients()
        if args.check:
            for status in statuses:
                state = (
                    "connected"
                    if status.configured
                    else ("installed" if status.installed else "not found")
                )
                print(f"{status.spec.name:<16} {state:<10} {status.detail}")
            return
        wanted = [args.client] if args.client else []
        if args.client and args.client.lower() == "all":
            wanted = [s.spec.id for s in statuses if s.spec.kind == "claude-code" or s.installed]
        if not wanted:
            if not sys.stdin.isatty():
                print(
                    "Which client? Pass one of: "
                    + ", ".join(s.spec.id for s in statuses)
                    + " (or 'all'). `breezy-trace connect --check` shows what is installed.",
                    file=sys.stderr,
                )
                raise SystemExit(2)
            print("AI clients Breezy Trace can connect to:\n")
            usable = [s for s in statuses if s.spec.kind == "claude-code" or s.installed]
            for index, status in enumerate(usable or statuses, start=1):
                mark = " (already connected)" if status.configured else ""
                print(f"  {index}. {status.spec.name} — {status.spec.blurb}{mark}")
            if not usable:
                print("\nNone detected — install one first, or see docs/MCP.md.")
                return
            try:
                answer = input("Connect which? [1]: ").strip() or "1"
            except EOFError:
                print("\nNo client selected.", file=sys.stderr)
                raise SystemExit(2) from None
            if not answer.isdigit() or not 1 <= int(answer) <= len(usable):
                parser.error("Invalid selection.")
            wanted = [usable[int(answer) - 1].spec.id]
        project_root = None
        if args.scope == "project":
            try:
                project_root = registry.resolve_git_root(Path.cwd())
            except ProjectError:
                parser.error("Not inside a Git repository; use --scope global.")
        exit_code = 0
        for client_id in wanted:
            try:
                for line in connect_service.connect_client(
                    client_id,
                    allow_writes=args.writes,
                    project=project_root,
                    scope={"global": "user"}.get(args.scope, args.scope),
                    dry_run=args.dry_run,
                ):
                    print(line)
            except connect_service.ConnectError as error:
                print(f"error: {error}", file=sys.stderr)
                exit_code = 1
        if exit_code == 0 and not args.dry_run:
            print("Restart the AI app to pick up Breezy Trace.")
        raise SystemExit(exit_code)

    if args.command == "setup":
        if remainder:
            parser.error(f"Unrecognized arguments: {' '.join(remainder)}")
        from breezy_trace.services import connect as connect_service
        from breezy_trace.services.setup import run_setup

        clients = None
        if args.skip_connect:
            clients = []
        elif args.connect_clients:
            expanded: list[str] = []
            for item in args.connect_clients:
                if item.lower() == "all":
                    expanded.extend(
                        s.spec.id
                        for s in connect_service.list_clients()
                        if s.spec.kind == "claude-code" or s.installed
                    )
                else:
                    expanded.append(item)
            clients = expanded
        raise SystemExit(
            run_setup(
                assume_yes=args.yes,
                clients=clients,
                allow_writes=args.writes,
            )
        )

    if args.command == "mcp":
        from breezy_trace.cli.mcp import serve

        return serve(allow_writes=args.allow_writes)

    if args.command == "timeline":
        if args.delete:
            if soft_delete_event(args.delete, db_path=registry.db_path):
                print("Event hidden from the timeline (soft-deleted; row kept).")
            else:
                print("No matching event, or it is already deleted.")
            return
        if args.restore:
            if restore_event(args.restore, db_path=registry.db_path):
                print("Event restored to the timeline.")
            else:
                print("No matching deleted event.")
            return
        project_id = ""
        if args.project:
            project = _timeline_project(registry, args.project)
            if project is None:
                return
            project_id = project.id
        rows = list_events(
            project_id,
            kinds=args.kind,
            source=args.source,
            limit=args.limit,
            include_deleted=args.all,
            db_path=registry.db_path,
        )
        mode = _output_mode(args)
        if mode == "json":
            emit_json("timeline", rows)
        elif mode == "plain":
            emit_rows(
                (
                    row["ts_utc"],
                    row["kind"],
                    row["source"],
                    row["title"],
                    "deleted" if row["deleted_at"] else "",
                )
                for row in rows
            )
        else:
            if not rows:
                print("No events recorded yet.")
            for row in rows:
                mark = " (deleted)" if row["deleted_at"] else ""
                print(
                    f"{format_when(row['ts_utc'])}  {row['kind']:<9} {row['source']:<12} "
                    f"{row['title']}{mark}"
                )
        return

    if args.command == "search":
        store = JournalStore(registry.db_path)
        if args.rebuild:
            count = store.rebuild_search_index()
            print(f"Search index rebuilt: {count} documents." if count else "No FTS5 support.")
            return
        if not args.query:
            parser.error("search needs a query (or --rebuild).")
        rows = store.search_all(args.query, limit=50, kinds=args.kind, project=args.project)
        mode = _output_mode(args)
        if mode == "json":
            emit_json("search", rows)
        elif mode == "plain":
            emit_rows(
                (
                    row["created_at"],
                    row["project_name"],
                    row["kind"],
                    row["title"],
                    row["status"],
                )
                for row in rows
            )
        else:
            if not rows:
                print("No matches.")
            for row in rows:
                print(
                    f"{format_when(row['created_at'])}  {row['project_name']}  "
                    f"[{row['kind']}] {row['title']}"
                )
                detail = " ".join((row["snippet"] or row["detail"] or "").split())
                if detail:
                    print(f"  {detail[:110]}")
        return

    if args.command == "backup":
        target = args.output or (
            data_dir()
            / f"breezy-trace-backup-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.sqlite3"
        )
        try:
            backup_database(database_path(), target)
        except (OSError, ValueError, RuntimeError) as error:
            parser.error(str(error))
        print(f"Backup created: {target.resolve()}")
        return

    if args.command == "restore":
        if not args.yes:
            parser.error(
                "Restore replaces the current local database. Re-run with --yes after making a backup."
            )
        try:
            restore_database(args.backup, database_path())
        except (OSError, ValueError, RuntimeError) as error:
            parser.error(str(error))
        print("Project data restored. Restart Breezy Trace before continuing.")
        return

    if args.command == "register":
        spec = args.path
        candidate = Path(spec).expanduser()
        remote = parse_remote_url("origin", spec)
        try:
            if remote is not None and not candidate.exists():
                project = registry.register_remote(spec, args.name)
                print(f"Registered remote-only project {project.name}: {project.remote_url}")
                print("(No local checkout — journal features only. See docs/adr/010.)")
            else:
                project = registry.register(candidate, args.name)
                print(f"Registered {project.name}: {project.path}")
        except ProjectError as error:
            parser.error(str(error))
        return

    if args.command == "unregister":
        if registry.unregister(args.project):
            print(f"Unregistered {args.project}")
        else:
            print(f"No registered project matched: {args.project}", file=sys.stderr)
            raise SystemExit(1)
        return

    if args.command == "projects":
        projects = registry.list_projects()
        mode = _output_mode(args)
        if mode == "json":
            emit_json(
                "projects",
                [
                    {
                        "name": project.name,
                        "path": project.path,
                        "remote": project.is_remote,
                        "warning": project_root_reason(Path(project.path)),
                    }
                    for project in projects
                ],
            )
        elif mode == "plain":
            for project in projects:
                reason = project_root_reason(Path(project.path))
                emit_rows(
                    [
                        (
                            project.name,
                            project.path,
                            *((reason,) if reason else ()),
                        )
                    ]
                )
        else:
            if not projects:
                print("No projects registered. Run: breezy-trace register <path>")
                return
            for project in projects:
                markers = []
                if project.is_remote:
                    markers.append("remote-only, no local checkout")
                reason = project_root_reason(Path(project.path))
                if reason is not None:
                    markers.append("home folder, not a real project")
                warning = f"  ({'; '.join(markers)})" if markers else ""
                print(f"{project.name}{warning}\n  {project.path}")
        return

    if args.command == "usage":
        from breezy_trace.services import usage as usage_svc

        action = args.usage_command
        if action == "status":
            info = usage_svc.usage_status(registry.db_path)
            mode = _output_mode(args)
            if mode == "json":
                emit_json("usage-status", info)
            elif mode == "plain":
                emit_rows((key, str(value)) for key, value in info.items())
            else:
                state = "on" if info["enabled"] else "off"
                print(f"usage log: {state} (detail {'on' if info['detail'] else 'off'})")
                print(f"retention: {info['retention_days']} days")
                print(f"rows: {info['row_count']}")
                if info["first_ts"]:
                    print(f"oldest: {info['first_ts']}  newest: {info['last_ts']}")
                if not info["enabled"]:
                    print("Enable with: breezy-trace config usage_log on")
        elif action == "purge":
            removed = usage_svc.purge(registry.db_path)
            print(
                f"Purged {removed} usage-log row(s) older than {usage_svc.retention_days()} days."
            )
        elif action == "export":
            project_id = None
            if args.project:
                match = _match_project(registry, args.project)
                if isinstance(match, list):
                    parser.error("Ambiguous project: " + ", ".join(p.name for p in match))
                if match is None:
                    parser.error(f"No registered project matches '{args.project}'.")
                project_id = match.id
            rows = usage_svc.usage_rows(registry.db_path, days=args.days, project_id=project_id)
            if args.json:
                emit_json("usage-export", rows)
            else:
                emit_rows(
                    (
                        row["ts_utc"],
                        row["source"],
                        row["channel"],
                        row["tool_or_command"],
                        row["returned_tokens"],
                        row["baseline_tokens"],
                        row["files_count"],
                    )
                    for row in rows
                )
        return

    if args.command == "stats":
        from breezy_trace.services import usage as usage_svc

        project_id = None
        if args.project:
            match = _match_project(registry, args.project)
            if isinstance(match, list):
                parser.error("Ambiguous project: " + ", ".join(p.name for p in match))
            if match is None:
                parser.error(f"No registered project matches '{args.project}'.")
            project_id = match.id
        data = usage_svc.stats(registry.db_path, days=args.days, project_id=project_id)
        mode = _output_mode(args)
        if mode == "json":
            emit_json("stats", data)
        elif mode == "plain":
            emit_rows(
                [
                    (
                        "agents",
                        data["agents"]["calls"],
                        data["agents"]["returned_tokens"],
                        data["agents"]["avoided_tokens_est"],
                    ),
                    (
                        "humans",
                        data["humans"]["calls"],
                        data["humans"]["returned_tokens"],
                        data["humans"]["avoided_tokens_est"],
                    ),
                    ("row_count", data["row_count"]),
                ]
            )
        else:
            window = f"last {args.days} days" if args.days else "all time"
            print(f"USAGE — {window} (all token figures estimated)\n")
            for label, key in (("Agents (MCP)", "agents"), ("Humans (CLI/TUI)", "humans")):
                agg = data[key]
                print(
                    f"{label}: {agg['calls']} calls · "
                    f"~{agg['returned_tokens']:,} tokens returned · "
                    f"~{agg['avoided_tokens_est']:,} est. avoided · "
                    f"ratio {agg['ratio_est']}x (est) · {agg['sessions']} session(s)"
                )
                if agg["baseline_exceeded"]:
                    print(f"  ({agg['baseline_exceeded']} call(s) returned more than baseline)")
            if data["by_tool"]:
                print("\nBy tool/command:")
                for item in data["by_tool"][:10]:
                    print(
                        f"  {item['tool_or_command']:<24} {item['calls']:>4} calls · "
                        f"~{item['avoided_tokens_est']:,} est. avoided"
                    )
            if data["daily_avoided_est"]:
                print("\nEst. avoided per day:")
                for day in data["daily_avoided_est"][-14:]:
                    print(f"  {day['day']}  ~{day['avoided_est']:,}")
            print(f"\n{data['method_note']}")
            if not data["row_count"]:
                print("No usage recorded yet — enable with: breezy-trace config usage_log on")
        return

    if args.command in {"status", "resume", "inspect", "branches", "git"}:
        project = _current_project(parser, registry)
        mode = _output_mode(args)
        if args.command == "status":
            status = inspect_status(Path(project.path))
            last_run = TestRunStore(registry.db_path).latest(project)
            if mode == "json":
                emit_json(
                    "status",
                    {
                        "name": project.name,
                        "path": project.path,
                        "last_test_run": last_run,
                        **jsonable(status),
                    },
                )
            elif mode == "plain":
                emit_kv(
                    [
                        ("name", project.name),
                        ("path", project.path),
                        ("branch", status.branch),
                        ("summary", status.summary),
                        ("ahead", status.ahead),
                        ("behind", status.behind),
                        ("staged", status.staged),
                        ("modified", status.modified),
                        ("untracked", status.untracked),
                        ("clean", status.clean),
                        ("last_test_run", summarize(last_run) or "none recorded"),
                    ]
                )
            else:
                print(f"{project.name} — {status.branch}")
                print(status.summary)
                print(f"Ahead: {status.ahead}  Behind: {status.behind}")
                if last_run:
                    print(f"Tests: {summarize(last_run)}")
        elif args.command in {"branches", "git"}:
            details = branch_intelligence(Path(project.path))
            if mode == "json":
                emit_json("branches", {"name": project.name, "path": project.path, **details})
            elif mode == "plain":
                emit_kv(
                    [
                        ("name", project.name),
                        ("path", project.path),
                        ("current_branch", details["current_branch"] or "(detached HEAD)"),
                        ("upstream", details["upstream"] or "not configured"),
                        ("behind", details["behind"]),
                        ("ahead", details["ahead"]),
                        ("stashes", len(details["stashes"])),
                    ]
                )
                emit_rows(("stash", item["ref"], item["subject"]) for item in details["stashes"])
                emit_rows(
                    ("local_branch", item["name"], item["sha"])
                    for item in details["local_branches"]
                )
                emit_rows(
                    ("remote_branch", item["name"], item["sha"])
                    for item in details["remote_branches"]
                )
                emit_rows(
                    ("unpushed", item["sha"], item["date"], item["subject"])
                    for item in details["unpushed_commits"]
                )
                emit_rows(
                    ("upstream_only", item["sha"], item["date"], item["subject"])
                    for item in details["upstream_only_commits"]
                )
            else:
                print(f"{project.name} — Git intelligence")
                print(f"Current branch: {details['current_branch'] or '(detached HEAD)'}")
                print(f"Upstream: {details['upstream'] or 'not configured'}")
                if details["upstream"]:
                    print(f"Behind / ahead: {details['behind']} / {details['ahead']}")
                print("\nLOCAL BRANCHES")
                for item in details["local_branches"]:
                    marker = " *" if item["name"] == details["current_branch"] else ""
                    print(f"- {item['name']} ({item['sha']}){marker}")
                print("\nCACHED REMOTE-TRACKING BRANCHES")
                for item in details["remote_branches"]:
                    print(f"- {item['name']} ({item['sha']})")
                print("\nLOCAL COMMITS NOT IN UPSTREAM")
                for item in details["unpushed_commits"]:
                    print(f"- {item['sha']} {format_date(item['date'])} {item['subject']}")
                if not details["unpushed_commits"]:
                    print("- None detected (or no upstream configured).")
                print("\nUPSTREAM COMMITS NOT IN LOCAL HEAD")
                for item in details["upstream_only_commits"]:
                    print(f"- {item['sha']} {format_date(item['date'])} {item['subject']}")
                if not details["upstream_only_commits"]:
                    print("- None detected (or no upstream configured).")
                print(f"\nStashes: {len(details['stashes'])}")
                print(
                    "Remote branch data is from local cached refs; run git fetch yourself to refresh."
                )
        elif args.command == "inspect":
            status = inspect_status(Path(project.path))
            details = inspect_details(Path(project.path))
            if mode == "json":
                emit_json(
                    "inspect",
                    {
                        "name": project.name,
                        "path": project.path,
                        "branch": status.branch,
                        "summary": status.summary,
                        "ahead": status.ahead,
                        "behind": status.behind,
                        **jsonable(details),
                    },
                )
            elif mode == "plain":
                emit_kv(
                    [
                        ("name", project.name),
                        ("path", project.path),
                        ("branch", status.branch),
                        ("summary", status.summary),
                        ("ahead", status.ahead),
                        ("behind", status.behind),
                        ("conflicts", details["conflicts"]),
                        ("stashes", details["stashes"]),
                        ("staged_diff", details["staged_diff"] or "No staged changes"),
                        (
                            "unstaged_diff",
                            details["unstaged_diff"] or "No unstaged tracked changes",
                        ),
                    ]
                )
            else:
                print(f"{project.name} — {status.branch}")
                print(f"Working tree: {status.summary}")
                print(f"Remote tracking: ahead {status.ahead}, behind {status.behind}")
                print(f"Merge conflicts: {details['conflicts']}")
                print(f"Stashes: {details['stashes']}")
                print("\nSTAGED DIFF")
                print(details["staged_diff"] or "No staged changes")
                print("\nUNSTAGED DIFF")
                print(details["unstaged_diff"] or "No unstaged tracked changes")
        elif mode != "text":
            _emit_resume_modes(project, registry, mode)
        else:
            _print_resume(project, registry)
        return

    if remainder:
        if args.command is None and len(remainder) == 1:
            target = Path(remainder[0]).expanduser()
            project = registry.find_by_path(target)
            unregistered_root = None
            if project is None:
                try:
                    root = registry.resolve_git_root(target)
                except ProjectError as error:
                    parser.error(str(error))
                reason = project_root_reason(root)
                if reason is not None:
                    parser.error(
                        f"This is {reason}, not a project. "
                        "Register the project folder inside it instead."
                    )
                unregistered_root = root
            else:
                registry.mark_opened(project.id)
            _run_tui(args, project, unregistered_root)
            return
        parser.error(f"Unrecognized arguments: {' '.join(remainder)}")

    project = None
    unregistered_root = None
    if args.command is None:
        project, unregistered_root = _launch_state(registry)
        if project is not None:
            registry.mark_opened(project.id)
    elif args.command == "home":
        active, unregistered_root = _launch_state(registry)
        if active is not None:
            unregistered_root = None
    _run_tui(args, project, unregistered_root)


if __name__ == "__main__":
    main()
