"""Append-only project event timeline with provenance (ADR-002).

``events`` is the shared timeline every writer appends to: notes, tasks,
decisions, visits today; Git sync and agent writes later. The editable tables
remain the truth for CRUD; events answer "what happened, when, and who did it".

``source`` is one of ``human:tui``, ``human:cli``, ``git``, ``system`` or
``agent:<client>``. ``record_event`` accepts an open connection so a writer
can append its event inside the same transaction as the row it describes.
"""

import json
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any

from breezy_trace.core.config import database_path
from breezy_trace.core.database import connect
from breezy_trace.core.time import iso_utc, parse_timestamp, utc_now

_SOURCE = re.compile(r"^(?:human:(?:tui|cli)|git|system|agent:[a-z0-9][a-z0-9_.-]*)$")

_COLUMNS = "id, project_id, ts_utc, kind, source, ref, title, body, meta_json, deleted_at"


def _stamp(ts: str | datetime | date | None) -> str:
    if ts is None:
        return iso_utc(utc_now())
    moment = parse_timestamp(ts)
    if moment is None:
        raise ValueError("Event timestamp must be ISO-8601 or a datetime.")
    return iso_utc(moment)


def record_event(
    project_id: str,
    kind: str,
    source: str,
    title: str,
    body: str = "",
    *,
    ref: str | None = None,
    meta: dict[str, Any] | None = None,
    ts: str | datetime | date | None = None,
    db_path: Path | None = None,
    connection: sqlite3.Connection | None = None,
) -> str:
    """Append one event and return its id.

    Pass ``connection`` to write inside the caller's transaction; otherwise a
    short-lived connection to ``db_path`` (or the configured database) is used.
    """
    kind, source, title = kind.strip(), source.strip(), title.strip()
    if not kind:
        raise ValueError("An event needs a kind.")
    if not _SOURCE.fullmatch(source):
        raise ValueError(
            "Event source must be human:tui, human:cli, git, system or agent:<client>."
        )
    if not title:
        raise ValueError("An event needs a title.")
    event_id = uuid.uuid4().hex
    stamp = _stamp(ts)
    meta_json = json.dumps(meta or {}, sort_keys=True)
    sql = f"INSERT INTO events ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)"
    params = (event_id, project_id, stamp, kind, source, ref, title, body, meta_json)
    if connection is not None:
        connection.execute(sql, params)
    else:
        with closing(connect(db_path or database_path())) as own, own:
            own.execute(sql, params)
    return event_id


def list_events(
    project_id: str = "",
    *,
    kinds: list[str] | tuple[str, ...] | None = None,
    source: str | None = None,
    limit: int = 50,
    include_deleted: bool = False,
    db_path: Path | None = None,
) -> list[sqlite3.Row]:
    """Newest-first events; ``project_id`` empty lists every project's events.

    Soft-deleted events (``deleted_at`` set, used by M24) are hidden unless
    ``include_deleted`` is true.
    """
    if limit < 1:
        raise ValueError("Limit must be at least 1.")
    query = f"SELECT {_COLUMNS} FROM events"
    clauses: list[str] = []
    params: list[Any] = []
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    wanted = [kind for kind in (kinds or []) if kind]
    if wanted:
        clauses.append(f"kind IN ({', '.join('?' for _ in wanted)})")
        params.extend(wanted)
    if source:
        clauses.append("source = ?")
        params.append(source)
    if not include_deleted:
        clauses.append("deleted_at IS NULL")
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY ts_utc DESC, rowid DESC LIMIT ?"
    params.append(limit)
    with closing(connect(db_path or database_path())) as connection, connection:
        return connection.execute(query, params).fetchall()


def soft_delete_event(event_id: str, *, db_path: Path | None = None) -> bool:
    """Hide one event from default reads by stamping ``deleted_at``.

    The row is kept — soft-delete is reversible via :func:`restore_event` and
    the append-only table is never rewritten. Returns False when the id is
    unknown or the event is already deleted.
    """
    with closing(connect(db_path or database_path())) as connection, connection:
        cursor = connection.execute(
            "UPDATE events SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
            (iso_utc(utc_now()), event_id),
        )
        return cursor.rowcount == 1


def restore_event(event_id: str, *, db_path: Path | None = None) -> bool:
    """Undo :func:`soft_delete_event`. Returns False when nothing changed."""
    with closing(connect(db_path or database_path())) as connection, connection:
        cursor = connection.execute(
            "UPDATE events SET deleted_at = NULL WHERE id = ? AND deleted_at IS NOT NULL",
            (event_id,),
        )
        return cursor.rowcount == 1
