"""Weekly review: a retrospective across projects (M20).

Where :mod:`breezy_trace.services.standup` looks forward ("what is next"),
the review looks back: focus sessions with their linked commits, decisions
made *and* superseded, completed work, notes, and what is still open —
the carry-over list reuses the M19 next-up engine so "still open" items
explain themselves the same way Resume does.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from breezy_trace.core.models import Project
from breezy_trace.core.resume import OpenTask, ResumeInput, next_up_items
from breezy_trace.core.time import parse_timestamp
from breezy_trace.services.focus import list_focus
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.standup import commits_since

MAX_CARRY_OVER = 3


@dataclass
class FocusReview:
    """One focus session that started inside the review window."""

    intent: str
    started_at: str
    ended_at: str | None
    minutes: int | None
    commit_count: int


@dataclass
class ProjectReview:
    name: str
    commits: list[tuple[str, str, str]] = field(default_factory=list)  # sha, date, subject
    focus: list[FocusReview] = field(default_factory=list)
    decisions: list[tuple[str, str]] = field(default_factory=list)  # title, decision
    superseded: list[str] = field(default_factory=list)  # decision titles
    done: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    carry_over: list[tuple[str, str]] = field(default_factory=list)  # title, why

    @property
    def has_activity(self) -> bool:
        return bool(
            self.commits
            or self.focus
            or self.decisions
            or self.superseded
            or self.done
            or self.notes
        )


def _session_minutes(started: str, ended: str | None) -> int | None:
    start, end = parse_timestamp(started), parse_timestamp(ended) if ended else None
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds() // 60))


def _carry_over(store: JournalStore, project: Project, now: datetime) -> list[tuple[str, str]]:
    """Top next-up items for still-open work, reusing the M19 engine."""
    rows = store.list_tasks(project, "open")
    items = next_up_items(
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
                for row in rows
            ],
        ),
        now,
    )
    return [(item.title, item.why) for item in items[:MAX_CARRY_OVER]]


def collect_review(
    db_path: Path,
    projects: list[Project],
    since: datetime,
    mine_only: bool = True,
    now: datetime | None = None,
) -> list[ProjectReview]:
    """One retrospective entry per project with activity in the window."""
    store = JournalStore(db_path)
    stamp = since.astimezone(UTC).isoformat()
    moment = now or datetime.now(UTC)
    report: list[ProjectReview] = []
    for project in projects:
        recorded = store.activity_since(project, stamp)
        sessions = [
            FocusReview(
                intent=row["intent"] or "Focus session",
                started_at=row["started_at_utc"],
                ended_at=row["ended_at_utc"],
                minutes=_session_minutes(row["started_at_utc"], row["ended_at_utc"]),
                commit_count=row["commit_count"],
            )
            for row in list_focus(project.id, limit=100, db_path=db_path)
            if (started := parse_timestamp(row["started_at_utc"])) is not None and started >= since
        ]
        entry = ProjectReview(
            name=project.name,
            commits=commits_since(Path(project.path), since, mine_only),
            focus=sessions,
            decisions=[(row["title"], row["decision"]) for row in recorded["decisions"]],
            superseded=[row["title"] for row in store.decisions_superseded_since(project, stamp)],
            done=[row["title"] for row in recorded["done"]],
            notes=[row["title"] for row in recorded["notes"]],
            carry_over=_carry_over(store, project, moment),
        )
        if entry.has_activity or entry.carry_over:
            report.append(entry)
    return report


def window_label(days: int) -> str:
    return "last 24 hours" if days == 1 else f"last {days} days"


def format_review(report: list[ProjectReview], days: int) -> str:
    """Markdown weekly review you can paste into a doc or chat."""
    out = [f"# Weekly review: {window_label(days)}", ""]
    if not any(entry.has_activity for entry in report):
        out += ["Nothing recorded in this window.", ""]
    for entry in report:
        out += [f"## {entry.name}"]
        if entry.commits or entry.done:
            out += ["", "**Shipped**"]
            out += [f"- `{sha}` {subject}" for sha, _day, subject in entry.commits]
            out += [f"- [x] {title}" for title in entry.done]
        if entry.focus:
            out += ["", "**Focus**"]
            for session in entry.focus:
                length = f"{session.minutes}m" if session.minutes is not None else "in progress"
                commits = (
                    f" · {session.commit_count} commit{'s' if session.commit_count != 1 else ''}"
                    if session.commit_count
                    else ""
                )
                out.append(f"- {session.intent} ({length}{commits})")
        if entry.decisions or entry.superseded:
            out += ["", "**Decisions**"]
            out += [f"- {title}: {decision}" for title, decision in entry.decisions]
            out += [f"- {title} (superseded)" for title in entry.superseded]
        if entry.notes:
            out += ["", "**Notes**"]
            out += [f"- {title}" for title in entry.notes]
        if entry.carry_over:
            out += ["", "**Still open**"]
            out += [f"- {title} — {why}" for title, why in entry.carry_over]
        out.append("")
    return "\n".join(out).rstrip() + "\n"
