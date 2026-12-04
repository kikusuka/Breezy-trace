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

from breezy_trace.config import database_path
from breezy_trace.core.time import iso_utc, parse_timestamp, utc_now
from breezy_trace.database import connect


def _stamp(value: datetime | str | None) -> str:
    moment = parse_timestamp(value) or utc_now()
    return iso_utc(moment)


def begin_visit(
    project_id: str,
    opened_at: datetime | str | None = None,
    db_path: Path | None = None,
) -> str:
    """Open a visit for ``project_id`` and return its id.

    Any visit left open for the same project (a crash or an unrecorded end)
    is closed at this visit's ``opened_at`` first, so at most one visit per
    project is ever open.
    """
    stamp = _stamp(opened_at)
    visit_id = uuid.uuid4().hex
    with closing(connect(db_path or database_path())) as connection, connection:
        connection.execute(
            "UPDATE visits SET closed_at_utc = ? WHERE project_id = ? AND closed_at_utc IS NULL",
            (stamp, project_id),
        )
        connection.execute(
            "INSERT INTO visits (id, project_id, opened_at_utc) VALUES (?, ?, ?)",
            (visit_id, project_id, stamp),
        )
    return visit_id


def end_visit(
    project_id: str,
    closed_at: datetime | str | None = None,
    db_path: Path | None = None,
) -> bool:
    """Close the open visit for ``project_id``. Returns True when one closed."""
    stamp = _stamp(closed_at)
    with closing(connect(db_path or database_path())) as connection, connection:
        cursor = connection.execute(
            "UPDATE visits SET closed_at_utc = ? WHERE project_id = ? AND closed_at_utc IS NULL",
            (stamp, project_id),
        )
    return cursor.rowcount > 0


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
