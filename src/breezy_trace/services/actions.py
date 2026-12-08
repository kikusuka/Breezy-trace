"""Manual actions shared by the terminal UI: the same operations the CLI exposes.

Each function does one explicit, local thing and returns a short human-readable result.
"""

import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from breezy_trace.core.backup import backup_database
from breezy_trace.core.events import list_events
from breezy_trace.core.models import Project
from breezy_trace.core.resume import OpenTask, ResumeInput, next_up_items
from breezy_trace.core.time import format_date, format_when
from breezy_trace.services.activity import FileActivityStore
from breezy_trace.services.agents import AgentSessionStore
from breezy_trace.services.code_index import PythonCodeIndex
from breezy_trace.services.focus import active_focus
from breezy_trace.services.git import (
    changed_files,
    hot_files,
    inspect_details,
    inspect_status,
    recent_commits,
)
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.metrics import find_todos
from breezy_trace.services.polyglot_index import TreeSitterCodeIndex
from breezy_trace.services.registry import ProjectError, ProjectRegistry
from breezy_trace.services.remotes import parse_remote_url
from breezy_trace.services.runners import detect_commands
from breezy_trace.services.secrets import find_secrets, redact_secrets
from breezy_trace.services.testruns import TestRunStore, summarize


def index_code(db_path: Path, project: Project) -> str:
    summary = PythonCodeIndex(db_path).index(project)
    parts = [
        (
            f"Python: {summary['files_indexed']} indexed, "
            f"{summary['files_unchanged']} unchanged, {summary['syntax_errors']} syntax errors"
        )
    ]
    if TreeSitterCodeIndex.available():
        other = TreeSitterCodeIndex(db_path).index(project)
        parts.append(
            f"Tree-sitter: {other['files_indexed']} indexed, {other['files_unchanged']} unchanged"
        )
    else:
        parts.append("other languages need: pip install 'breezy-trace[code]'")
    return " · ".join(parts)


def scan_activity(db_path: Path, project: Project) -> str:
    summary = FileActivityStore(db_path).scan(project)
    return (
        f"Scanned working tree: {summary['paths']} changed paths, "
        f"{summary['events_created']} new activity events."
    )


def sync_sessions(db_path: Path, project: Project) -> str:
    count = AgentSessionStore(db_path).sync(project)
    return f"Scanned local agent indexes; {count} session records inserted or refreshed."


def backup_now(db_path: Path, target_dir: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = target_dir / f"breezy-trace-backup-{stamp}.sqlite3"
    backup_database(db_path, target)
    return target.resolve()


def _one_line(text: str, limit: int = 240) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _task_marker(task) -> str:
    """`` · high · due 2026-01-01`` style suffix for handoff task lines."""
    parts = []
    if task["priority"] != "normal":
        parts.append(task["priority"])
    if task["due"]:
        parts.append(f"due {task['due']}")
    return f" ({' · '.join(parts)})" if parts else ""


def build_handoff(db_path: Path, project: Project) -> str:
    """Markdown summary of where a project stands, for a teammate or any coding agent.

    Handoff v2 leads with the explainable next-up list, then focus, pinned
    and recent notes, tasks with priority/due markers, active decisions,
    the event timeline, commits and hot files. Built only from local Git
    state and what you recorded in the journal.
    """
    path = Path(project.path)
    status = inspect_status(path)
    store = JournalStore(db_path)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    git_ok = status.branch != "unknown"
    out = [
        f"# {project.name}: handoff",
        "",
        f"_Generated {stamp} by Breezy Trace from local data._",
        "",
        f"- Path: `{project.path}`",
        f"- Branch: `{status.branch}`",
        (
            f"- Working tree: {status.staged} staged, {status.modified} modified, "
            f"{status.untracked} untracked"
        ),
    ]
    if status.ahead or status.behind:
        out.append(f"- Upstream: {status.ahead} ahead, {status.behind} behind")
    last_run = TestRunStore(db_path).latest(project)
    if last_run:
        out.append(f"- Last test run: {summarize(last_run)}")

    open_tasks = store.list_tasks(project, "open")
    details = inspect_details(path) if git_ok else {}
    changes_total = changed_files(path, limit=1)[0] if git_ok else 0
    pinned = store.list_entries(project, limit=1, pinned=True)
    next_up = next_up_items(
        ResumeInput(
            name=project.name,
            path=project.path,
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

    out += ["", "## Next up"]
    for item in next_up:
        out.append(f"- **{_one_line(item.title, 100)}** — {_one_line(item.why, 140)}")
    if not next_up:
        out.append("- Nothing queued.")

    focus = active_focus(db_path=db_path)
    if focus is not None and focus["project_id"] == project.id:
        intent = f" — {focus['intent']}" if focus["intent"] else ""
        out += [
            "",
            "## Focus",
            f"- Session open since {format_when(focus['started_at_utc'])}{intent}",
        ]

    pinned_notes = store.list_entries(project, limit=3, pinned=True)
    if pinned_notes:
        out += ["", "## Pinned notes"]
        for note in pinned_notes:
            body = f": {_one_line(note['body'])}" if note["body"] else ""
            out.append(
                f"- **{_one_line(note['title'], 100)}** ({format_when(note['created_at'])}){body}"
            )

    out += ["", "## Latest notes"]
    notes = [row for row in store.list_entries(project, limit=5) if not row["pinned"]][:3]
    for note in notes:
        body = f": {_one_line(note['body'])}" if note["body"] else ""
        out.append(
            f"- **{_one_line(note['title'], 100)}** ({format_when(note['created_at'])}){body}"
        )
    if not notes and not pinned_notes:
        out.append("- None recorded.")

    out += ["", "## Open tasks"]
    out += [
        f"- [ ] {_one_line(task['title'], 140)}{_task_marker(task)}" for task in open_tasks
    ] or ["- None."]

    out += ["", "## Decisions"]
    decisions = store.list_decisions(project, limit=5, status="active")
    for decision in decisions:
        why = f" (why: {_one_line(decision['context'], 140)})" if decision["context"] else ""
        out.append(
            f"- **{_one_line(decision['title'], 100)}**: {_one_line(decision['decision'], 160)}{why}"
        )
    if not decisions:
        out.append("- None recorded.")
    superseded = len(store.list_decisions(project, limit=100, status="superseded"))
    if superseded:
        out.append(
            f"- _{superseded} superseded decision{'s' if superseded != 1 else ''} on record._"
        )

    events = list_events(project.id, limit=8, db_path=db_path)
    if events:
        out += ["", "## Recent activity"]
        for row in events:
            out.append(
                f"- `{format_when(row['ts_utc'])}` {row['kind']} · {row['source']} — "
                f"{_one_line(row['title'], 100)}"
            )

    out += ["", "## Recent commits"]
    commits = recent_commits(path, limit=8)
    out += [
        f"- `{c['sha']}` {format_date(c['date'])} {_one_line(c['subject'], 120)}" for c in commits
    ] or ["- No commits available."]

    hot = hot_files(path, days=30, limit=6)
    if hot:
        out += ["", "## Most changed files (30 days)"]
        out += [f"- `{name}` ({count} commits)" for name, count in hot]
    text = "\n".join(out) + "\n"
    # Handoffs leave the machine (agents, chat, teammates): never let a
    # credential-looking span through, and say so honestly (M21).
    kinds = find_secrets(text)
    if kinds:
        text = redact_secrets(text)
        text += f"\n_{len(kinds)} possible secret(s) redacted before export._\n"
    return text


def export_handoff(db_path: Path, project: Project, target_dir: Path) -> Path:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", project.name).strip("-") or "project"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"handoff-{slug}-{stamp}.md"
    target.write_text(build_handoff(db_path, project), encoding="utf-8")
    return target.resolve()


def build_context(db_path: Path, project: Project) -> str:
    """Markdown context file for coding agents (M27) — safe to commit.

    Unlike the handoff (a point-in-time briefing), the context file is meant
    to live *inside* the repository where agents read it at session start:
    project identity, detected commands, and the durable journal state
    (next-up, open tasks, active decisions, pinned notes). It is curated —
    no timeline dump, no file contents, no environment data — and passes
    through the same secret redaction as the handoff before leaving the
    process.
    """
    path = Path(project.path)
    status = inspect_status(path)
    store = JournalStore(db_path)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    git_ok = status.branch != "unknown"
    out = [
        f"# {project.name} — agent context",
        "",
        "_Generated " + stamp + " by Breezy Trace from local data. Safe to commit: curated fields "
        "only, secrets redacted._",
        "",
        "## Project",
        f"- Path: `{project.path}`",
        f"- Branch: `{status.branch}`",
        (
            f"- Working tree: {status.staged} staged, {status.modified} modified, "
            f"{status.untracked} untracked"
        ),
    ]
    if status.ahead or status.behind:
        out.append(f"- Upstream: {status.ahead} ahead, {status.behind} behind")
    last_run = TestRunStore(db_path).latest(project)
    if last_run:
        out.append(f"- Last test run: {summarize(last_run)}")

    commands = detect_commands(path)
    out += ["", "## Commands"]
    out += [
        f"- `{command.display}` — {command.label} ({command.source})" for command in commands
    ] or ["- None detected."]

    open_tasks = store.list_tasks(project, "open")
    details = inspect_details(path) if git_ok else {}
    changes_total = changed_files(path, limit=1)[0] if git_ok else 0
    pinned = store.list_entries(project, limit=1, pinned=True)
    next_up = next_up_items(
        ResumeInput(
            name=project.name,
            path=project.path,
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

    out += ["", "## Next up"]
    out += [
        f"- **{_one_line(item.title, 100)}** — {_one_line(item.why, 140)}" for item in next_up
    ] or ["- Nothing queued."]

    out += ["", "## Open tasks"]
    out += [
        f"- [ ] {_one_line(task['title'], 140)}{_task_marker(task)}" for task in open_tasks
    ] or ["- None."]

    decisions = store.list_decisions(project, limit=8, status="active")
    if decisions:
        out += ["", "## Active decisions"]
        for decision in decisions:
            why = f" (why: {_one_line(decision['context'], 140)})" if decision["context"] else ""
            out.append(
                f"- **{_one_line(decision['title'], 100)}**: "
                f"{_one_line(decision['decision'], 160)}{why}"
            )

    pinned_notes = store.list_entries(project, limit=3, pinned=True)
    if pinned_notes:
        out += ["", "## Pinned notes"]
        for note in pinned_notes:
            body = f": {_one_line(note['body'])}" if note["body"] else ""
            out.append(f"- **{_one_line(note['title'], 100)}**{body}")

    out += [
        "",
        "## Refresh",
        "- `breezy-trace handoff` — the full live briefing (activity, commits, hot files).",
        "- `breezy-trace resume` — where you left off, with reasons.",
        "- Regenerate this file after big changes; it is a snapshot, not live data.",
    ]
    text = "\n".join(out) + "\n"
    kinds = find_secrets(text)
    if kinds:
        text = redact_secrets(text)
        text += f"\n_{len(kinds)} possible secret(s) redacted before export._\n"
    return text


def export_context(db_path: Path, project: Project, target_dir: Path) -> Path:
    """Write the context file under a stable, repo-friendly name."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", project.name).strip("-") or "project"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{slug}-agent-context.md"
    target.write_text(build_context(db_path, project), encoding="utf-8")
    return target.resolve()


def import_todos(
    db_path: Path, project: Project, limit: int = 50, source: str = "human:cli"
) -> str:
    """Turn TODO/FIXME comments into tasks. Re-running never duplicates a task, and no
    more than ``limit`` are created at once so a noisy codebase cannot flood the list."""
    store = JournalStore(db_path, source=source)
    existing = {row["title"] for row in store.list_tasks(project)}
    added = skipped = deferred = 0
    for name, line, text in find_todos(Path(project.path)):
        title = f"{text}  [{name}]"[:200]
        if title in existing:
            skipped += 1
        elif added >= limit:
            deferred += 1
        else:
            store.add_task(project, title, f"Imported from {name}:{line}", origin="todo")
            existing.add(title)
            added += 1
    message = f"Imported {added} task{'s' if added != 1 else ''} from TODO/FIXME comments"
    if skipped:
        message += f" ({skipped} already tracked)"
    if deferred:
        message += f"; {deferred} more waiting, run it again"
    return message + "."


_PROJECT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,79}$")


def _redact(text: str) -> str:
    """Remove credentials a user may have typed into a URL from any message we show."""
    return re.sub(r"(://)[^/\s@]+@", r"\1", text)


def _valid_parent(parent: Path) -> Path:
    parent = parent.expanduser()
    if not parent.is_dir():
        raise ProjectError(f"{parent} is not a folder that exists.")
    return parent


def create_project(registry: ProjectRegistry, parent: Path, name: str) -> Project:
    """Make a new folder with an empty Git repository and register it.

    This is the one place Trace writes to disk outside its own database, and only
    because you asked for a new project. It never touches an existing repository.
    """
    name = name.strip()
    if not _PROJECT_NAME.match(name) or name.endswith((".", " ")):
        raise ProjectError("Use letters, numbers, spaces, '.', '_' or '-' in the project name.")
    target = _valid_parent(parent) / name
    if target.exists() and any(target.iterdir()) and not (target / ".git").exists():
        raise ProjectError(f"{target} already exists and is not empty.")
    target.mkdir(exist_ok=True)
    if not (target / ".git").exists():
        try:
            result = subprocess.run(
                ["git", "init", "-q", str(target)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise ProjectError(f"Could not run git: {error}") from error
        if result.returncode != 0:
            raise ProjectError("git init failed: " + (result.stderr.strip() or "unknown error"))
    return registry.register(target)


def clone_name(url: str) -> str:
    remote = parse_remote_url("origin", url)
    base = remote.slug.rsplit("/", 1)[-1] if remote else Path(url.rstrip("/\\")).name
    return base.removesuffix(".git")


def clone_project(registry: ProjectRegistry, url: str, parent: Path) -> Project:
    """``git clone`` a remote (GitHub, GitLab, ...) into ``parent`` and register it.

    Uses the network only because you asked. Credentials stay with Git; Trace never
    stores or shows them, and Git is told not to prompt (the terminal UI owns the screen).
    """
    url = url.strip()
    if not url or url.startswith("-") or any(char.isspace() for char in url):
        raise ProjectError("That does not look like a repository URL.")
    name = clone_name(url)
    if not _PROJECT_NAME.match(name):
        raise ProjectError("Could not work out a folder name from that URL.")
    target = _valid_parent(parent) / name
    if target.exists():
        raise ProjectError(f"{target} already exists.")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        result = subprocess.run(
            ["git", "clone", "--", url, str(target)],
            check=False,
            capture_output=True,
            text=True,
            timeout=900,
            env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise ProjectError("git clone took too long and was stopped.") from error
    except OSError as error:
        raise ProjectError(f"Could not run git: {error}") from error
    if result.returncode != 0:
        lines = [line for line in result.stderr.strip().splitlines() if line.strip()]
        raise ProjectError("git clone failed: " + _redact(lines[-1] if lines else "unknown error"))
    return registry.register(target)


def clean_path_text(text: str) -> str:
    """Tidy a path typed or pasted (or dropped from Explorer): trim spaces and the quotes
    Windows adds around paths that contain spaces."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def adopt_folder(registry: ProjectRegistry, folder: Path) -> Project:
    """Register ``folder``, first creating an empty Git repository if it has none."""
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise ProjectError(f"{folder} is not a folder.")
    if not (folder / ".git").exists():
        try:
            result = subprocess.run(
                ["git", "init", "-q", str(folder)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise ProjectError(f"Could not run git: {error}") from error
        if result.returncode != 0:
            raise ProjectError("git init failed: " + (result.stderr.strip() or "unknown error"))
    return registry.register(folder)


def resolve_open_target(registry: ProjectRegistry, target: Path, confirm_init) -> Project:
    """The project for ``target`` (a folder from Explorer or the shell): reuse it when
    registered, register it when it is a Git repository, and for a plain folder ask
    ``confirm_init(message)`` before creating a repository there."""
    target = Path(clean_path_text(str(target))).expanduser().resolve()
    existing = registry.find_by_path(target)
    if existing is not None:
        return existing
    try:
        return registry.register(target)
    except ProjectError as error:
        if not target.is_dir() or not str(error).startswith("Not inside a Git repository"):
            raise
        message = (
            f"{target} is not a Git repository.\n"
            "Create an empty Git repository here and add it to Breezy Trace?"
        )
        if not confirm_init(message):
            raise ProjectError("Cancelled; nothing was changed.") from error
        return adopt_folder(registry, target)
