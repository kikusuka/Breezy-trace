"""Focus sessions: a declared stretch of heads-down work on one project.

At most one session is open at a time across all projects — you can only
be focused on one thing. Starting records a ``focus`` event on the project
timeline; ending records a second one carrying the duration, so the story
of the session survives in the append-only events table (ADR-002) even
though the row itself is edited once.
"""

import sqlite3
import uuid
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


def list_focus(
    project_id: str = "", limit: int = 20, db_path: Path | None = None
) -> list[sqlite3.Row]:
    """Newest-first sessions; ``project_id`` empty lists every project's."""
    if limit < 1:
        raise ValueError("Limit must be at least 1.")
    query = """SELECT id, project_id, task_id, intent, started_at_utc, ended_at_utc
               FROM focus_sessions"""
    params: tuple[str, ...] = ()
    if project_id:
        query += " WHERE project_id = ?"
        params = (project_id,)
    query += " ORDER BY started_at_utc DESC, rowid DESC LIMIT ?"
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(query, (*params, limit)).fetchall()
