"""The packaged demo workspace: a small, believable project with seeded history.

``breezy-trace demo`` builds ``pomo-demo`` — a tiny pomodoro timer — inside the
application data directory, gives it a week of dated commits, and seeds the
journal, tasks, decisions and visits a real project would have collected. Every
Trace surface (Resume, timeline, lobby pick-up, standup, search) has something
to show, so a first-time user can explore without touching their own code.

The workspace is disposable: it lives under ``data_dir()`` and ``--rebuild``
wipes and recreates it. Nothing outside that folder is ever written.
"""

import os
import shutil
import subprocess
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from breezy_trace.core.config import data_dir
from breezy_trace.core.models import Project
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectError, ProjectRegistry
from breezy_trace.services.visits import begin_visit, end_visit

DEMO_DIRNAME = "pomo-demo"
GIT_IDENT = {
    "GIT_AUTHOR_NAME": "Demo User",
    "GIT_AUTHOR_EMAIL": "demo@localhost",
    "GIT_COMMITTER_NAME": "Demo User",
    "GIT_COMMITTER_EMAIL": "demo@localhost",
}


# ---------------------------------------------------------------- demo files

_GITIGNORE = "__pycache__/\n*.pyc\nstats.json\n"

_README_V1 = """\
# pomo

A tiny pomodoro timer for the terminal. No dependencies, no daemon — it just
prints what to do next.

## Usage

    python -m pomo            # one 25-minute focus block
    python -m pomo 50         # a 50-minute block

## Development

    python -m pytest
"""

_README_V2 = """\
# pomo

A tiny pomodoro timer for the terminal. No dependencies, no daemon — it just
prints what to do next.

## Usage

    python -m pomo            # one 25-minute focus block
    python -m pomo 50         # a 50-minute block
    python -m pomo stats      # sessions recorded so far

Stats live in `~/.pomo/stats.json` so they are easy to inspect or delete.

## Development

    python -m pytest
"""

_INIT = '"""pomo — a tiny terminal pomodoro timer."""\n\n__version__ = "0.3.1"\n'

_TIMER_V1 = '''\
"""Focus/break timing. Pure functions so they stay easy to test."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Phase:
    name: str
    seconds: int


PHASES = (
    Phase("focus", 25 * 60),
    Phase("short break", 5 * 60),
    Phase("focus", 25 * 60),
    Phase("long break", 15 * 60),
)


def phase_at(elapsed_seconds: int) -> Phase:
    """Which phase the timer is in after ``elapsed_seconds``."""
    total = 0
    for phase in PHASES:
        total += phase.seconds
        if elapsed_seconds < total:
            return phase
    return PHASES[-1]


def remaining_in_phase(elapsed_seconds: int) -> tuple[Phase, int]:
    """Return the current phase and the seconds left in it."""
    total = 0
    for phase in PHASES:
        total += phase.seconds
        if elapsed_seconds < total:
            return phase, total - elapsed_seconds
    return PHASES[-1], 0
'''

_TIMER_V2 = _TIMER_V1.replace(
    '''def phase_at(elapsed_seconds: int) -> Phase:
    """Which phase the timer is in after ``elapsed_seconds``."""
    total = 0
    for phase in PHASES:
        total += phase.seconds
        if elapsed_seconds < total:
            return phase
    return PHASES[-1]


def remaining_in_phase(elapsed_seconds: int) -> tuple[Phase, int]:
    """Return the current phase and the seconds left in it."""
    total = 0
    for phase in PHASES:
        total += phase.seconds
        if elapsed_seconds < total:
            return phase, total - elapsed_seconds
    return PHASES[-1], 0''',
    '''_CYCLE = sum(phase.seconds for phase in PHASES)


def phase_at(elapsed_seconds: int) -> Phase:
    """Which phase the timer is in after ``elapsed_seconds``.

    The cycle wraps: once every phase has run, the timer starts over.
    """
    elapsed = elapsed_seconds % _CYCLE
    total = 0
    for phase in PHASES:
        total += phase.seconds
        if elapsed < total:
            return phase
    return PHASES[-1]


def remaining_in_phase(elapsed_seconds: int) -> tuple[Phase, int]:
    """Return the current phase and the seconds left in it."""
    elapsed = elapsed_seconds % _CYCLE
    total = 0
    for phase in PHASES:
        total += phase.seconds
        if elapsed < total:
            return phase, total - elapsed
    return PHASES[-1], 0''',
)

_STATS_V1 = '''\
"""Session stats kept in a local JSON file."""

import json
from pathlib import Path

STATS_FILE = Path.home() / ".pomo" / "stats.json"


def load() -> list[dict]:
    try:
        return json.loads(STATS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save(sessions: list[dict]) -> None:
    STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATS_FILE.write_text(json.dumps(sessions, indent=2), encoding="utf-8")
'''

_STATS_V2 = (
    _STATS_V1
    + '''

def record_session(minutes: int, completed: bool = True) -> None:
    """Append one finished (or abandoned) session to the stats file."""
    sessions = load()
    sessions.append({"minutes": minutes, "completed": completed})
    save(sessions)
'''
)

_STATS_V3 = _STATS_V2.replace(
    '"""Session stats kept in a local JSON file."""',
    '"""Session stats kept in a local JSON file."""\n\n# TODO: add a --weekly flag that rolls sessions up by ISO week.',
)

_CLI = '''\
"""Command-line entry point: ``python -m pomo [start] [MINUTES]|stats``."""

import argparse

from . import stats
from .timer import phase_at, remaining_in_phase


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pomo", description="Tiny terminal pomodoro timer.")
    parser.add_argument("command", nargs="?", default="start", choices=["start", "stats"])
    parser.add_argument("minutes", nargs="?", type=int, default=25)
    args = parser.parse_args(argv)

    if args.command == "stats":
        sessions = stats.load()
        if not sessions:
            print("No sessions recorded yet.")
            return 0
        for entry in sessions:
            state = "done" if entry["completed"] else "abandoned"
            print(f"- {entry['minutes']} min ({state})")
        return 0

    phase, left = remaining_in_phase(args.minutes * 60)
    print(f"{phase.name}: {left // 60}m {left % 60}s left")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_TESTS = """\
from pomo.timer import PHASES, phase_at, remaining_in_phase


def test_first_phase_is_focus():
    phase, left = remaining_in_phase(0)
    assert phase.name == "focus"
    assert left == 25 * 60


def test_phase_boundaries():
    assert phase_at(25 * 60).name == "short break"
    assert phase_at(30 * 60).name == "focus"


def test_wraps_around_after_the_last_phase():
    total = sum(phase.seconds for phase in PHASES)
    assert phase_at(total).name == "focus"
"""


@dataclass(frozen=True)
class _DemoCommit:
    days_ago: int
    hour: int
    minute: int
    subject: str
    files: dict[str, str] = field(default_factory=dict)


_COMMITS: tuple[_DemoCommit, ...] = (
    _DemoCommit(
        9,
        18,
        12,
        "Initial commit: timer core and CLI",
        {
            ".gitignore": _GITIGNORE,
            "README.md": _README_V1,
            "pomo/__init__.py": _INIT,
            "pomo/timer.py": _TIMER_V1,
            "pomo/cli.py": _CLI,
        },
    ),
    _DemoCommit(
        7,
        9,
        41,
        "Add session stats in a local JSON file",
        {"pomo/stats.py": _STATS_V1},
    ),
    _DemoCommit(
        5,
        20,
        15,
        "Record finished focus sessions",
        {"pomo/stats.py": _STATS_V2},
    ),
    _DemoCommit(
        4,
        8,
        45,
        "Add tests for phase math",
        {"tests/test_timer.py": _TESTS},
    ),
    _DemoCommit(
        2,
        19,
        5,
        "Fix phase wrap-around after the last break",
        {"pomo/timer.py": _TIMER_V2},
    ),
    _DemoCommit(
        1,
        12,
        20,
        "Document the stats command",
        {"README.md": _README_V2, "pomo/stats.py": _STATS_V3},
    ),
)


# -------------------------------------------------------------------- build


def demo_root() -> Path:
    """Where the demo workspace lives: inside the app data directory."""
    return data_dir() / DEMO_DIRNAME


def _git(root: Path, *args: str, when: datetime | None = None) -> None:
    env = None
    if when is not None:
        stamp = when.isoformat()
        env = {
            **os.environ,
            **GIT_IDENT,
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_DATE": stamp,
        }
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise ProjectError(f"git {' '.join(args)} failed: {result.stderr.strip()}")


def _commit_time(commit: _DemoCommit, now: datetime) -> datetime:
    moment = now - timedelta(days=commit.days_ago)
    return moment.replace(hour=commit.hour, minute=commit.minute, second=0, microsecond=0)


def _build_workspace(root: Path, now: datetime) -> None:
    """Write the demo project and give it a week of dated commits."""
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    for spec in _COMMITS:
        for relative, content in spec.files.items():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", spec.subject, when=_commit_time(spec, now))


def _seed_memory(project: Project, registry: ProjectRegistry, now: datetime) -> None:
    """Journal entries, tasks, decisions and visits a week of use would leave."""
    store = JournalStore(registry.db_path, source="system")

    def at(days: int, hour: int = 12, minute: int = 0) -> datetime:
        return (now - timedelta(days=days)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )

    store.add_decision(
        project,
        "Stats stay in a JSON file",
        "Keep stats in a single JSON file under ~/.pomo — no database "
        "dependency for a timer this small.",
        "Evaluated SQLite vs a flat file",
        at=at(8, 10),
    )
    store.add_decision(
        project,
        "No daemon mode",
        "pomo only prints the current phase; cron and shell aliases cover "
        "scheduling without a background process.",
        at=at(6, 16),
    )
    store.add_note(
        project,
        "Phase math stays pure",
        "phase_at and remaining_in_phase take elapsed seconds only — no clock "
        "access, so tests need no mocking.",
        at=at(4, 9),
    )
    rollup_id = store.add_note(
        project,
        "Next up: weekly rollup",
        "Stats are a flat list for now. A --weekly flag grouping by ISO week is "
        "the obvious next step; see the TODO in pomo/stats.py.",
        at=at(1, 21),
    )
    store.set_note_pinned(project, rollup_id, True, at=at(2, 8))
    done_id = store.add_task(
        project, "Ship the phase-wrap fix", "Wrap the cycle after the last break.", at=at(3, 14)
    )
    store.complete_task(project, done_id, at=at(2, 19, 30))
    store.add_task(
        project,
        "Add --weekly rollup to stats",
        "Group sessions by ISO week; see the TODO in pomo/stats.py.",
        priority="high",
        at=at(2, 11),
    )
    store.add_task(
        project,
        "Write a --help example for the README",
        priority="low",
        due=(datetime.now(UTC).date() + timedelta(days=14)).isoformat(),
        at=at(5, 8),
    )

    for days_ago, duration in ((3, 42), (2, 18), (1, 55)):
        opened = at(days_ago, 19)
        begin_visit(project.id, opened, db_path=registry.db_path, source="system")
        end_visit(
            project.id,
            opened + timedelta(minutes=duration),
            db_path=registry.db_path,
            source="system",
        )


def _remove_tree(root: Path) -> None:
    """Delete the demo workspace, clearing the read-only bits Git puts on objects."""
    if os.name == "nt":
        for dirpath, dirnames, filenames in os.walk(root):
            for name in (*dirnames, *filenames):
                with suppress(OSError):
                    os.chmod(os.path.join(dirpath, name), 0o666)
    try:
        shutil.rmtree(root)
    except OSError as error:
        raise ProjectError(f"Could not clear the demo workspace: {error}") from error


def ensure_demo(registry: ProjectRegistry, rebuild: bool = False) -> tuple[Project, bool]:
    """Return the demo project, building and seeding it on first use.

    The second element is True when the workspace was (re)built just now.
    Reusing an existing workspace whose journal is empty (for example after a
    database reset) reseeds it; a populated one is left exactly as it is.
    """
    root = demo_root()
    now = datetime.now(UTC)

    existing = registry.find_by_path(root)
    if existing is not None and not rebuild:
        return existing, False
    if rebuild and (existing is not None or root.exists()):
        registry.unregister(str(root))
        _remove_tree(root)
    elif root.exists() and not (root / ".git").exists():
        raise ProjectError(
            f"{root} exists but is not the demo repository. Remove it or run with --rebuild."
        )

    created = not (root / ".git").exists()
    if created:
        _build_workspace(root, now)
    project = registry.register(root)
    counts = JournalStore(registry.db_path).project_counts(project)
    if created or not any(counts.values()):
        _seed_memory(project, registry, now)
    return project, created
