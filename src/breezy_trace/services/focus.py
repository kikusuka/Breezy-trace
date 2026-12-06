"""Focus sessions: a declared stretch of heads-down work on one project.

At most one session is open at a time across all projects — you can only
be focused on one thing. Starting records a ``focus`` event on the project
timeline; ending records a second one carrying the duration, so the story
of the session survives in the append-only events table (ADR-002) even
though the row itself is edited once.
"""

import sqlite3
import uuid
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from pathlib import Path

from breezy_trace.core.config import database_path
from breezy_trace.core.database import connect
from breezy_trace.core.events import record_event
from breezy_trace.core.time import iso_utc, parse_timestamp, utc_now


def _stamp(value: datetime | str | None) -> str:
    moment = parse_timestamp(value) or utc_now()
    return iso_utc(moment)


def _minutes(started: str, ended: str) -> int:
    opened, closed = parse_timestamp(started), parse_timestamp(ended)
    if opened is None or closed is None:
        return 0
    return max(0, int((closed - opened).total_seconds() // 60))


def _require_project(connection: sqlite3.Connection, project_id: str) -> None:
    exists = connection.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not exists:
        raise ValueError("Project is not registered in this Breezy Trace database.")


def start_focus(
    project_id: str,
    intent: str = "",
    task_id: str | None = None,
    db_path: Path | None = None,
    source: str = "human:cli",
    at: datetime | str | None = None,
) -> str:
    """Open a focus session and return its id.

    Raises ``ValueError`` when the project is unknown, another session is
    already open anywhere, or ``task_id`` does not belong to the project.
    """
    intent = intent.strip()
    stamp = _stamp(at)
    session_id = uuid.uuid4().hex
    with closing(connect(db_path or database_path())) as connection, connection:
        _require_project(connection, project_id)
        open_row = connection.execute(
            "SELECT id FROM focus_sessions WHERE ended_at_utc IS NULL"
        ).fetchone()
        if open_row is not None:
            raise ValueError("A focus session is already open. End it before starting another.")
        if task_id is not None:
            task = connection.execute(
                "SELECT 1 FROM project_tasks WHERE id = ? AND project_id = ?",
                (task_id, project_id),
            ).fetchone()
            if task is None:
                raise ValueError("That task does not belong to this project.")
        connection.execute(
            """INSERT INTO focus_sessions
               (id, project_id, task_id, intent, started_at_utc)
               VALUES (?, ?, ?, ?, ?)""",
            (session_id, project_id, task_id, intent, stamp),
        )
        record_event(
            project_id,
            "focus",
            source,
            intent or "Focus session",
            ref=session_id,
            meta={"phase": "start"},
            ts=stamp,
            connection=connection,
        )
    return session_id


def end_focus(
    session_id: str | None = None,
    db_path: Path | None = None,
    source: str = "human:cli",
    at: datetime | str | None = None,
) -> str | None:
    """Close the open focus session (or ``session_id``) and return its id.

    Returns ``None`` when nothing was open. The end event carries the
    session's duration in minutes so the timeline tells the whole story.
    """
    stamp = _stamp(at)
    with closing(connect(db_path or database_path())) as connection, connection:
        if session_id is None:
            row = connection.execute(
                """SELECT id, project_id, intent, started_at_utc FROM focus_sessions
                   WHERE ended_at_utc IS NULL"""
            ).fetchone()
        else:
            row = connection.execute(
                """SELECT id, project_id, intent, started_at_utc FROM focus_sessions
                   WHERE id = ? AND ended_at_utc IS NULL""",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        connection.execute(
            "UPDATE focus_sessions SET ended_at_utc = ? WHERE id = ?",
            (stamp, row["id"]),
        )
        minutes = _minutes(row["started_at_utc"], stamp)
        title = row["intent"] or "Focus session"
        record_event(
            row["project_id"],
            "focus",
            source,
            f"{title} · {minutes}m" if minutes else title,
            ref=row["id"],
            meta={"phase": "end", "minutes": minutes},
            ts=stamp,
            connection=connection,
        )
    return row["id"]


def active_focus(db_path: Path | None = None) -> sqlite3.Row | None:
    """The currently open session, or ``None``."""
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(
            """SELECT id, project_id, task_id, intent, started_at_utc
               FROM focus_sessions WHERE ended_at_utc IS NULL"""
        ).fetchone()


def get_session(session_id: str, db_path: Path | None = None) -> sqlite3.Row | None:
    """One session joined with its project's path, or ``None``."""
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(
            """SELECT s.id, s.project_id, s.task_id, s.intent,
                      s.started_at_utc, s.ended_at_utc, p.path AS project_path
               FROM focus_sessions s
               JOIN projects p ON p.id = s.project_id
               WHERE s.id = ?""",
            (session_id,),
        ).fetchone()


def link_commits(
    session_id: str,
    commits: list[dict[str, str]],
    db_path: Path | None = None,
) -> int:
    """Record commits observed during a session; returns how many were new.

    ``commits`` are ``{"sha", "subject", "committed_at"}`` dicts, normally from
    ``services.git.commits_between``. Re-linking is idempotent: the
    ``(session_id, sha)`` primary key makes repeats no-ops, so a repair pass
    can safely re-scan older sessions.
    """
    with closing(connect(db_path or database_path())) as connection, connection:
        session = connection.execute(
            "SELECT project_id FROM focus_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if session is None:
            raise ValueError("Focus session not found.")
        added = 0
        for commit in commits:
            sha = (commit.get("sha") or "").strip()
            if not sha:
                continue
            cursor = connection.execute(
                """INSERT OR IGNORE INTO focus_commits
                   (session_id, project_id, sha, subject, committed_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    session_id,
                    session["project_id"],
                    sha,
                    commit.get("subject", ""),
                    commit.get("committed_at") or None,
                ),
            )
            added += cursor.rowcount
    return added


def link_session_commits(
    session_id: str,
    commit_fetcher: Callable[[Path, str, str], list[dict[str, str]]],
    db_path: Path | None = None,
) -> int:
    """Scan the session's window for commits and store the links.

    ``commit_fetcher`` is ``services.git.commits_between`` passed by the
    caller — services may not import each other (ADR-001), so the Git read
    stays at the edge. Only ended sessions can be linked; open ones return 0.
    Idempotent: re-scanning adds only commits not already linked.
    """
    session = get_session(session_id, db_path)
    if session is None or session["ended_at_utc"] is None:
        return 0
    commits = commit_fetcher(
        Path(session["project_path"]),
        session["started_at_utc"],
        session["ended_at_utc"],
    )
    return link_commits(session_id, commits, db_path=db_path)


def session_commits(session_id: str, db_path: Path | None = None) -> list[sqlite3.Row]:
    """Linked commits for one session, oldest first."""
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(
            """SELECT sha, subject, committed_at FROM focus_commits
               WHERE session_id = ? ORDER BY committed_at, rowid""",
            (session_id,),
        ).fetchall()


def list_focus(
    project_id: str = "", limit: int = 20, db_path: Path | None = None
) -> list[sqlite3.Row]:
    """Newest-first sessions; ``project_id`` empty lists every project's.

    Each row carries ``commit_count`` — how many commits were linked while
    the session was open (filled by ``link_commits``).
    """
    if limit < 1:
        raise ValueError("Limit must be at least 1.")
    query = """SELECT s.id, s.project_id, s.task_id, s.intent,
                      s.started_at_utc, s.ended_at_utc,
                      (SELECT COUNT(*) FROM focus_commits fc
                       WHERE fc.session_id = s.id) AS commit_count
               FROM focus_sessions s"""
    params: tuple[str, ...] = ()
    if project_id:
        query += " WHERE s.project_id = ?"
        params = (project_id,)
    query += " ORDER BY s.started_at_utc DESC, s.rowid DESC LIMIT ?"
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(query, (*params, limit)).fetchall()
