"""Resume v2 view model (UX-SPEC 6.3).

Pure data in, render-ready model out: no widgets, no I/O, no clock reads —
``now`` is passed in so every derivation is deterministic and unit-testable.
The screen gathers service data into :class:`ResumeInput`; :func:`build_resume`
derives everything the renderer needs. :func:`next_up_items` is the M19 rules
engine: every suggestion carries the inputs that produced it in ``why``.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime

from breezy_trace.core.models import GitStatus
from breezy_trace.core.time import format_when, parse_timestamp

TIMELINE_PREVIEW = 8
NEXT_UP_MAX = 3

# kind -> glyph name in ui/theme/glyphs.py; ``done`` tasks upgrade to "clean".
KIND_GLYPHS = {
    "note": "node",
    "task": "node_open",
    "decision": "decision",
    "visit": "bullet",
    "commit": "block",
    "merge": "changed",
    "focus": "changed",
    "test": "changed",
}

# source -> badge text shown on every timeline entry (UX-SPEC 6.3).
SOURCE_BADGES = {
    "human:tui": "you",
    "human:cli": "cli",
    "git": "git",
    "system": "system",
}


@dataclass
class TimelineRow:
    """One raw ``events`` row, newest-first, as gathered by the screen."""

    ts: str
    kind: str
    source: str
    title: str
    detail: str = ""
    done: bool = False


@dataclass
class TimelineEntry:
    """A timeline row ready to render."""

    when: datetime | None
    kind: str
    source: str
    badge: str
    glyph: str
    title: str
    detail: str


@dataclass
class OpenTask:
    """An open task as gathered for next-up ordering (Tasks v2)."""

    title: str
    created_at: str
    priority: str = "normal"
    due: str | None = None


@dataclass
class NextUpItem:
    """One suggestion with the rule inputs that produced it (``why``)."""

    title: str
    why: str
    hint: str = ""


@dataclass
class WelcomeBack:
    """The "where you left off" block."""

    last_seen: str
    duration: str | None
    note_title: str | None
    note_snippet: str | None
    commits: int
    files_changed: int
    lines_added: int
    lines_deleted: int


@dataclass
class ResumeInput:
    """Everything the screen gathered; the VM derives the rest."""

    name: str
    path: str
    remote_label: str | None = None
    status: GitStatus | None = None  # None means Git is unavailable
    previous_visit_opened: str | None = None
    previous_visit_closed: str | None = None
    last_note_title: str | None = None
    last_note_body: str | None = None
    pinned_note_title: str | None = None
    since_commits: int = 0
    since_files: int = 0
    since_added: int = 0
    since_deleted: int = 0
    open_tasks: list[OpenTask] = field(default_factory=list)
    focus_started: str | None = None  # open focus session start, ISO
    focus_intent: str | None = None
    events: list[TimelineRow] = field(default_factory=list)
    changes: list[tuple[str, str]] = field(default_factory=list)  # (letter, path)
    changes_total: int = 0
    staged: int = 0
    modified: int = 0
    untracked: int = 0
    conflicts: int = 0
    stashes: int = 0
    commands: list[tuple[str, str]] = field(default_factory=list)  # (label, source)


@dataclass
class ResumeVM:
    """Render-ready Resume screen model."""

    name: str
    path: str
    remote_label: str | None
    status: GitStatus | None
    first_visit: bool
    welcome_back: WelcomeBack | None
    focus: str | None
    next_up: list[NextUpItem]
    timeline: list[TimelineEntry]
    changes: list[tuple[str, str]]
    changes_total: int
    staged: int
    modified: int
    untracked: int
    conflicts: int
    stashes: int
    commands: list[tuple[str, str]]


def _duration_text(seconds: float | None) -> str | None:
    if seconds is None or seconds < 0:
        return None
    minutes = int(seconds // 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    days = hours // 24
    return f"{days} day{'s' if days != 1 else ''}"


def _note_snippet(body: str | None, limit: int = 140) -> str | None:
    if not body:
        return None
    snippet = " ".join(body.split())
    if not snippet:
        return None
    return snippet[: limit - 1] + "…" if len(snippet) > limit else snippet


def _timeline_entry(row: TimelineRow) -> TimelineEntry:
    glyph = KIND_GLYPHS.get(row.kind, "bullet")
    if row.kind == "task" and row.done:
        glyph = "clean"
    return TimelineEntry(
        when=parse_timestamp(row.ts),
        kind=row.kind,
        source=row.source,
        badge=SOURCE_BADGES.get(row.source, row.source),
        glyph=glyph,
        title=row.title,
        detail=row.detail,
    )


def _focus_label(data: ResumeInput, now: datetime) -> str | None:
    """``"In focus · 25 min — intent"`` for the open session, or ``None``."""
    started = parse_timestamp(data.focus_started) if data.focus_started else None
    if started is None:
        return None
    elapsed = _duration_text(max(0.0, (now - started).total_seconds()))
    label = "In focus"
    if elapsed == "under a minute":
        label += " · just started"
    elif elapsed is not None:
        label += f" · {elapsed}"
    intent = (data.focus_intent or "").strip()
    if intent:
        label += f" — {intent}"
    return label


def _due_reason(due: str | None, now: datetime) -> str | None:
    """'due today', 'overdue · due 2026-02-08' or 'due 2026-03-01'."""
    if not due:
        return None
    try:
        day = datetime.fromisoformat(due).date()
    except ValueError:
        return f"due {due}"
    today = now.date()
    if day < today:
        return f"overdue · due {due}"
    if day == today:
        return "due today"
    return f"due {due}"


def _due_bucket(due: str | None, now: datetime) -> str:
    """``overdue``/``today``/``future``/``none`` for the next-up score."""
    if not due:
        return "none"
    try:
        day = datetime.fromisoformat(due).date()
    except ValueError:
        return "future"
    today = now.date()
    if day < today:
        return "overdue"
    if day == today:
        return "today"
    return "future"


# Next-up scores: blocking Git state first, then tasks by priority with the
# due date breaking ties inside a priority band, then ambient suggestions.
_SCORE_CONFLICTS = 1000
_SCORE_UNCOMMITTED = 250
_SCORE_PINNED = 50
_TASK_PRIORITY = {"high": 500, "normal": 300, "low": 100}
_TASK_DUE = {"overdue": 300, "today": 200, "future": 100, "none": 0}


def next_up_items(data: ResumeInput, now: datetime) -> list[NextUpItem]:
    """Ranked, explainable next-step suggestions (at most ``NEXT_UP_MAX``).

    Every candidate states the rule inputs in ``why``: merge conflicts and
    uncommitted work come from Git, tasks combine priority and due state with
    their age, and a pinned note is offered last as a revisit prompt.
    """
    candidates: list[tuple[int, NextUpItem]] = []

    if data.conflicts:
        count = data.conflicts
        noun = "conflict" if count == 1 else "conflicts"
        candidates.append(
            (
                _SCORE_CONFLICTS,
                NextUpItem(
                    title=f"{count} merge {noun} to resolve",
                    why="git reports unresolved merge conflicts",
                    hint="4 Git",
                ),
            )
        )
    changes = data.changes_total or (data.staged + data.modified + data.untracked)
    if changes and not data.conflicts:
        noun = "change" if changes == 1 else "changes"
        candidates.append(
            (
                _SCORE_UNCOMMITTED,
                NextUpItem(
                    title=f"{changes} uncommitted {noun}",
                    why="working tree has uncommitted work",
                    hint="4 Git",
                ),
            )
        )

    for task in data.open_tasks:
        priority = _TASK_PRIORITY.get(task.priority, _TASK_PRIORITY["normal"])
        score = priority + _TASK_DUE[_due_bucket(task.due, now)]
        reasons = [
            reason
            for reason in (
                _due_reason(task.due, now),
                f"{task.priority} priority" if task.priority != "normal" else None,
            )
            if reason
        ]
        if not reasons:
            reasons.append("open task")
        reasons.append(f"added {format_when(task.created_at, now)}")
        candidates.append(
            (
                score,
                NextUpItem(
                    title=task.title,
                    why=" · ".join(reasons),
                    hint="t add · x complete",
                ),
            )
        )

    if data.pinned_note_title:
        candidates.append(
            (
                _SCORE_PINNED,
                NextUpItem(
                    title=data.pinned_note_title,
                    why="pinned note — you flagged this to revisit",
                    hint="3 Journal",
                ),
            )
        )

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in candidates[:NEXT_UP_MAX]]


def build_resume(data: ResumeInput, now: datetime) -> ResumeVM:
    """Derive the Resume v2 view model from gathered data."""
    opened = parse_timestamp(data.previous_visit_opened)
    closed = parse_timestamp(data.previous_visit_closed)
    first_visit = opened is None

    welcome_back: WelcomeBack | None = None
    if opened is not None:
        duration = None
        if closed is not None and closed >= opened:
            duration = _duration_text((closed - opened).total_seconds())
        welcome_back = WelcomeBack(
            last_seen=format_when(opened, now),
            duration=duration,
            note_title=data.last_note_title,
            note_snippet=_note_snippet(data.last_note_body),
            commits=data.since_commits,
            files_changed=data.since_files,
            lines_added=data.since_added,
            lines_deleted=data.since_deleted,
        )

    return ResumeVM(
        name=data.name,
        path=data.path,
        remote_label=data.remote_label,
        status=data.status,
        first_visit=first_visit,
        welcome_back=welcome_back,
        focus=_focus_label(data, now),
        next_up=next_up_items(data, now),
        timeline=[_timeline_entry(row) for row in data.events[:TIMELINE_PREVIEW]],
        changes=data.changes,
        changes_total=data.changes_total,
        staged=data.staged,
        modified=data.modified,
        untracked=data.untracked,
        conflicts=data.conflicts,
        stashes=data.stashes,
        commands=data.commands,
    )


def timeline_row_from_event(row) -> TimelineRow:
    """Convert an ``events`` sqlite3.Row into a :class:`TimelineRow`."""
    done = False
    meta = row["meta_json"] if "meta_json" in row.keys() else ""  # noqa: SIM118
    if meta:
        try:
            done = bool(json.loads(meta).get("completed"))
        except (ValueError, AttributeError):
            done = False
    return TimelineRow(
        ts=row["ts_utc"],
        kind=row["kind"],
        source=row["source"],
        title=row["title"],
        detail=row["body"] or "",
        done=done,
    )
