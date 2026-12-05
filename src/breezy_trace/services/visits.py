"""Project visit records: when a project page was opened and when it ended.

A visit starts when a project page opens and ends when the user returns to
the lobby, switches projects, or quits. ``closed_at_utc`` stays NULL only for
a visit whose end was never recorded (for example a crash); the next visit
for the same project closes it at the new visit's ``opened_at``, the best
bound available, per ADR-003.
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


def begin_visit(
    project_id: str,
    opened_at: datetime | str | None = None,
    db_path: Path | None = None,
    source: str = "system",
) -> str:
    """Open a visit for ``project_id`` and return its id.

    Any visit left open for the same project (a crash or an unrecorded end)
    is closed at this visit's ``opened_at`` first, so at most one visit per
    project is ever open. ``source`` is the provenance recorded on the
    timeline events (ADR-002); the TUI passes ``human:tui``.
    """
    stamp = _stamp(opened_at)
    visit_id = uuid.uuid4().hex
    with closing(connect(db_path or database_path())) as connection, connection:
        stale = connection.execute(
            """UPDATE visits SET closed_at_utc = ?
               WHERE project_id = ? AND closed_at_utc IS NULL
               RETURNING id""",
            (stamp, project_id),
        ).fetchall()
        for row in stale:
            record_event(
                project_id,
                "visit",
                "system",
                "Closed visit",
                ref=row["id"],
                meta={"auto_closed": True},
                ts=stamp,
                connection=connection,
            )
        connection.execute(
            "INSERT INTO visits (id, project_id, opened_at_utc) VALUES (?, ?, ?)",
            (visit_id, project_id, stamp),
        )
        record_event(
            project_id,
            "visit",
            source,
            "Opened project",
            ref=visit_id,
            ts=stamp,
            connection=connection,
        )
    return visit_id


def end_visit(
    project_id: str,
    closed_at: datetime | str | None = None,
    db_path: Path | None = None,
    source: str = "system",
) -> bool:
    """Close the open visit for ``project_id``. Returns True when one closed."""
    stamp = _stamp(closed_at)
    with closing(connect(db_path or database_path())) as connection, connection:
        row = connection.execute(
            """UPDATE visits SET closed_at_utc = ?
               WHERE project_id = ? AND closed_at_utc IS NULL
               RETURNING id, opened_at_utc""",
            (stamp, project_id),
        ).fetchone()
        if row is None:
            return False
        meta: dict[str, int] = {}
        opened = parse_timestamp(row["opened_at_utc"])
        ended = parse_timestamp(stamp)
        if opened is not None and ended is not None:
            meta["duration_seconds"] = max(0, int((ended - opened).total_seconds()))
        record_event(
            project_id,
            "visit",
            source,
            "Closed visit",
            ref=row["id"],
            meta=meta,
            ts=stamp,
            connection=connection,
        )
    return True


def list_visits(
    project_id: str = "", limit: int = 20, db_path: Path | None = None
) -> list[sqlite3.Row]:
    """Newest-first visits; ``project_id`` empty lists every project's visits."""
    if limit < 1:
        raise ValueError("Limit must be at least 1.")
    query = "SELECT id, project_id, opened_at_utc, closed_at_utc FROM visits"
    params: tuple[str, ...] = ()
    if project_id:
        query += " WHERE project_id = ?"
        params = (project_id,)
    query += " ORDER BY opened_at_utc DESC LIMIT ?"
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(query, (*params, limit)).fetchall()
