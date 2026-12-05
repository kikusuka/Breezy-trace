"""Command-line entry point."""

import argparse
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from breezy_trace import __version__
from breezy_trace.cli.prompt import SHELLS, SNIPPETS, prompt_segment
from breezy_trace.core.backup import backup_database, restore_database
from breezy_trace.core.config import data_dir, database_path
from breezy_trace.core.models import Project
from breezy_trace.core.time import format_date, format_when
from breezy_trace.services import integrate
from breezy_trace.services.actions import (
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
from breezy_trace.services.editor import NOTE_TEMPLATE, EditorError, edit_text, parse_note_text
from breezy_trace.services.git import (
    branch_intelligence,
    inspect_details,
    inspect_status,
    recent_commits,
)
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.metrics import find_todos
from breezy_trace.services.polyglot_index import LANGUAGE_EXTENSIONS, TreeSitterCodeIndex
from breezy_trace.services.registry import ProjectError, ProjectRegistry, project_root_reason
from breezy_trace.services.standup import collect_standup, format_standup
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
    config.add_argument("key", nargs="?", help="Setting key to configure.")
    config.add_argument(
        "value", nargs="?", choices=("on", "off"), help="Set value to 'on' or 'off'."
    )

    register = commands.add_parser("register", help="Register a local Git project.")
    register.add_argument("path", nargs="?", default=".")
    register.add_argument("--name", help="Optional display name.")

    unregister = commands.add_parser("unregister", help="Unregister a project by name or path.")
    unregister.add_argument("project")

    commands.add_parser("projects", help="List registered projects.")
    commands.add_parser("home", help="Open the global project dashboard.")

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
    commands.add_parser("status", help="Show read-only Git status for the current project.")
    commands.add_parser(
        "inspect", help="Show detailed read-only Git changes, conflicts, and stashes."
    )
    commands.add_parser(
        "branches",
        aliases=["git"],
        help="Show local branches, upstream state, and cached remote commits.",
    )
    commands.add_parser("resume", help="Show the context needed to resume the current project.")
    handoff = commands.add_parser(
        "handoff", help="Print a Markdown summary to paste into any agent or hand to a teammate."
    )
    handoff.add_argument("--out", type=Path, help="Write the summary to this file instead.")
    todos = commands.add_parser(
        "todos", help="List TODO/FIXME comments in tracked files, or turn them into tasks."
    )
    todos.add_argument(
        "--import",
        dest="import_tasks",
        action="store_true",
        help="Create a task for each comment that is not already tracked.",
    )
    open_cmd = commands.add_parser(
        "open", help="Open a folder in Breezy Trace, adding it first if needed (used by Explorer)."
    )
    open_cmd.add_argument("path", nargs="?", type=Path, help="Folder to open (default: here).")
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
    prompt = commands.add_parser(
        "prompt", help="Print the current project's state for a shell prompt (silent elsewhere)."
    )
    prompt.add_argument("--fast", action="store_true", help="Project name and open tasks only.")
    prompt.add_argument("--unicode", action="store_true", help="Use ± ↑ ↓ ✓ ○ instead of ASCII.")
    prompt.add_argument("--init", choices=SHELLS, help="Print setup code for a shell and exit.")
    search = commands.add_parser(
        "search", help="Search notes, tasks and decisions across every project."
    )
    search.add_argument("query", help="Text to look for.")

    note = commands.add_parser("note", help="Add a note to the current registered project.")
    note.add_argument(
        "title", nargs="?", help="Note title. Omit it to write the note in your editor."
    )
    note.add_argument("--body", default="", help="Note content.")

    task = commands.add_parser("task", help="Add a task to the current registered project.")
    task.add_argument("title")
    task.add_argument("--details", default="", help="Additional task details.")

    tasks = commands.add_parser("tasks", help="List tasks for the current registered project.")
    tasks.add_argument("--all", action="store_true", help="Include completed tasks.")

    done = commands.add_parser("done", help="Mark a project task as complete.")
    done.add_argument("task_id")

    commands.add_parser("journal", help="Show recent notes for the current project.")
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
    calls = code_commands.add_parser(
        "calls", help="Show syntactic Python call sites with explicit uncertainty."
    )
    calls.add_argument("query", nargs="?", help="Filter by caller or callee name.")
    calls.add_argument("--limit", type=int, default=100)
    code_commands.add_parser("languages", help="Show built-in and optional language support.")
    code_imports = code_commands.add_parser(
        "imports", help="List indexed imports, optionally filtered by module."
    )
    code_imports.add_argument("query", nargs="?")
    code_imports.add_argument("--limit", type=int, default=100)

    sessions = commands.add_parser(
        "sessions", help="List detected coding-agent sessions for this project."
    )
    sessions.add_argument(
        "--sync",
        action="store_true",
        help="Discover local Claude Code and OpenCode session metadata first.",
    )

    decision = commands.add_parser("decision", help="Record a project decision.")
    decision.add_argument("title")
    decision.add_argument("decision")
    decision.add_argument("--context", default="", help="Context behind the decision.")
    return parser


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
    return input("[y/N] ").strip().lower() in ("y", "yes")


def _open_path(args: argparse.Namespace, registry: ProjectRegistry, target: Path) -> None:
    """Open a folder exactly like ``breezy-trace open`` does."""
    try:
        project = resolve_open_target(registry, target, _confirm_init)
    except ProjectError as error:
        print(f"error: {error}", file=sys.stderr)
        if sys.stdin.isatty():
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


def _print_resume(project, registry: ProjectRegistry) -> None:
    status = inspect_status(Path(project.path))
    store = JournalStore(registry.db_path)
    print(f"{project.name} — {project.path}")
    print(f"Branch: {status.branch}")
    print(f"Working tree: {status.summary}")
    print(f"Remote tracking: ahead {status.ahead}, behind {status.behind}")

    tasks = store.list_tasks(project, status="open")
    print(f"\nNEXT TASKS ({len(tasks)})")
    for item in tasks[:10]:
        suffix = f" — {item['details']}" if item["details"] else ""
        print(f"- {item['title']}{suffix}")
    if not tasks:
        print("- No open tasks recorded.")

    notes = store.list_entries(project, limit=5)
    print("\nRECENT NOTES")
    for entry in notes:
        print(f"- {entry['title']}: {entry['body']}" if entry["body"] else f"- {entry['title']}")
    if not notes:
        print("- No notes recorded.")

    decisions = store.list_decisions(project, limit=3)
    print("\nRECENT DECISIONS")
    for item in decisions:
        print(f"- {item['title']}: {item['decision']}")
    if not decisions:
        print("- No decisions recorded.")

    sessions = AgentSessionStore(registry.db_path).list_sessions(project, limit=5)
    print("\nRECENT AGENT SESSIONS")
    for session in sessions:
        print(
            f"- {session['provider']} {session['external_id']} ({format_when(session['started_at'])})"
        )
    if not sessions:
        print("- No sessions indexed. Run: breezy-trace sessions --sync")

    commits = recent_commits(Path(project.path), limit=5)
    print("\nRECENT COMMITS (local history)")
    for commit in commits:
        print(f"- {format_date(commit['date'])} {commit['sha']} {commit['subject']}")
    if not commits:
        print("- No commits available.")


def _run_self_test() -> int:
    """Boot the real terminal UI headlessly and exercise its core screens.

    This is used by the frozen binaries: it proves that Textual's data files,
    the theme, the lobby and the help screen all made it into the bundle.
    """

    import asyncio
    import shutil
    import tempfile

    temp_data_dir = Path(tempfile.mkdtemp(prefix="breezy-trace-self-test-"))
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


def main() -> None:
    parser = build_parser()
    shortcut, argv = _extract_shortcut(parser, sys.argv[1:])
    args, remainder = parser.parse_known_args(argv)

    if args.self_test:
        raise SystemExit(_run_self_test())

    # --- config command ---
    if args.command == "config":
        from breezy_trace.services.settings import load_settings, save_setting

        settings = load_settings()
        if not args.key:
            # List all settings
            if settings:
                for key, value in settings.items():
                    print(f"{key}: {value}")
            else:
                print("No settings configured.")
        else:
            # Set a setting: KEY on|off
            value = args.value
            if value not in ("on", "off"):
                parser.error(f"Value must be 'on' or 'off', got '{value}'")
            save_setting(args.key, value)
            print(f"Set {args.key} to {value}.")
        return

    if args.command == "update":
        if remainder:
            parser.error(f"Unrecognized arguments: {' '.join(remainder)}")
        from breezy_trace.services import updater

        raise SystemExit(updater.run_update(check=args.check, assume_yes=args.yes))

    registry = ProjectRegistry()

    if shortcut is not None:
        if args.command is not None or remainder:
            parser.error(f"Unrecognized arguments: {' '.join([shortcut, *remainder])}")
        _open_shortcut(parser, args, registry, shortcut)
        return

    if args.command in {
        "note",
        "task",
        "tasks",
        "done",
        "journal",
        "decision",
        "sessions",
        "activity",
        "code",
        "handoff",
        "todos",
    }:
        project = _current_project(parser, registry)
        store = JournalStore(registry.db_path)
        try:
            if args.command == "code":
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
                        print(
                            "Other languages not indexed. Install optional support with: "
                            "pip install 'breezy-trace[code]'"
                        )
                elif args.code_command == "calls":
                    records = PythonCallGraph().scan(project, query=args.query, limit=args.limit)
                    if not records:
                        print("No Python call sites found.")
                    for item in records:
                        print(
                            f"{item['path']}:{item['line']}  {item['caller']} -> {item['callee']} [{item['resolution']}]"
                        )
                    print("Note: call sites are syntactic observations; targets are not resolved.")
                elif args.code_command == "languages":
                    print("Built-in: Python")
                    print("Optional Tree-sitter languages:")
                    for language, extensions in LANGUAGE_EXTENSIONS.items():
                        print(f"- {language}: {', '.join(sorted(extensions))}")
                    print(
                        "Tree-sitter package: "
                        + ("installed" if TreeSitterCodeIndex.available() else "not installed")
                    )
                elif args.code_command == "search":
                    results = code_index.search(project, args.query, args.limit)
                    if not results:
                        print("No matching symbols. Run: breezy-trace code index")
                    for item in results:
                        print(
                            f"{item['path']}:{item['line']}  "
                            f"{item['kind']:<16} {item['qualified_name']} [{item.get('language', 'python')}]"
                        )
                elif args.code_command == "imports":
                    results = code_index.imports(project, args.query, args.limit)
                    if not results:
                        print("No matching imports. Run: breezy-trace code index")
                    for item in results:
                        print(
                            f"{item['path']}:{item['line']}  "
                            f"{item['module']} [{item.get('language', 'python')}]"
                        )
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
            elif args.command == "todos":
                if args.import_tasks:
                    print(import_todos(registry.db_path, project))
                else:
                    found = find_todos(Path(project.path))
                    for name, line, text in found:
                        print(f"{name}:{line}  {text}")
                    print(f"{len(found)} TODO/FIXME comment{'s' if len(found) != 1 else ''}.")
            elif args.command == "task":
                task_id = store.add_task(project, args.title, args.details)
                print(f"Added task: {args.title} ({task_id})")
            elif args.command == "tasks":
                for item in store.list_tasks(project, None if args.all else "open"):
                    marker = "x" if item["status"] == "done" else " "
                    print(f"[{marker}] {item['title']}  ({item['id']})")
            elif args.command == "done":
                if store.complete_task(project, args.task_id):
                    print("Task marked complete.")
                else:
                    print("No open task matched that ID.", file=sys.stderr)
                    raise SystemExit(1)
            elif args.command == "sessions":
                session_store = AgentSessionStore(registry.db_path)
                if args.sync:
                    count = session_store.sync(project)
                    print(
                        f"Scanned local agent indexes; {count} session records inserted or refreshed."
                    )
                records = session_store.list_sessions(project)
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
                if not entries:
                    print('No journal entries yet. Add one with: breezy-trace note "Title"')
                for entry in entries:
                    print(f"{format_when(entry['created_at'])}  {entry['title']}")
                    if entry["body"]:
                        print(f"  {entry['body']}")
            elif args.command == "decision":
                store.add_decision(project, args.title, args.decision, args.context)
                print(f"Recorded decision: {args.title}")
            elif args.command == "handoff":
                text = build_handoff(registry.db_path, project)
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
            print(segment)
        return

    if args.command == "standup":
        days = max(1, args.days)
        since = datetime.now(UTC) - timedelta(days=days)
        report = collect_standup(
            registry.db_path, registry.list_projects(), since, mine_only=not args.all_authors
        )
        print(format_standup(report, days), end="")
        return

    if args.command == "search":
        rows = JournalStore(registry.db_path).search_all(args.query, limit=50)
        if not rows:
            print("No matches.")
        for row in rows:
            print(
                f"{format_when(row['created_at'])}  {row['project_name']}  "
                f"[{row['kind']}] {row['title']}"
            )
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
        try:
            project = registry.register(Path(args.path), args.name)
        except ProjectError as error:
            parser.error(str(error))
        print(f"Registered {project.name}: {project.path}")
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
        if not projects:
            print("No projects registered. Run: breezy-trace register <path>")
            return
        for project in projects:
            warning = (
                "  (home folder, not a real project)"
                if project_root_reason(Path(project.path)) is not None
                else ""
            )
            print(f"{project.name}{warning}\n  {project.path}")
        return

    if args.command in {"status", "resume", "inspect", "branches", "git"}:
        project = _current_project(parser, registry)
        if args.command == "status":
            status = inspect_status(Path(project.path))
            print(f"{project.name} — {status.branch}")
            print(status.summary)
            print(f"Ahead: {status.ahead}  Behind: {status.behind}")
        elif args.command in {"branches", "git"}:
            details = branch_intelligence(Path(project.path))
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
            print(f"{project.name} — {status.branch}")
            print(f"Working tree: {status.summary}")
            print(f"Remote tracking: ahead {status.ahead}, behind {status.behind}")
            print(f"Merge conflicts: {details['conflicts']}")
            print(f"Stashes: {details['stashes']}")
            print("\nSTAGED DIFF")
            print(details["staged_diff"] or "No staged changes")
            print("\nUNSTAGED DIFF")
            print(details["unstaged_diff"] or "No unstaged tracked changes")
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
