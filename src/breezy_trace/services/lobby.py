"""Lobby read models: per-project "where you left off" summaries.

Three small queries cover every registered project at once — newest visit,
newest note title and open-task count — so the lobby never does per-project
round trips.
"""

from contextlib import closing
from pathlib import Path

from breezy_trace.core.database import connect
from breezy_trace.core.lobby import LeftOff


def left_off_summaries(db_path: Path) -> dict[str, LeftOff]:
    """Map ``project_id`` to its :class:`LeftOff` summary (missing keys = no data)."""
    with closing(connect(db_path)) as connection, connection:
        visits = {
            row["project_id"]: row["last_seen"]
            for row in connection.execute(
                """SELECT project_id, MAX(opened_at_utc) AS last_seen
                   FROM visits GROUP BY project_id"""
            )
        }
        notes = {
            row["project_id"]: row["title"]
            for row in connection.execute(
                """SELECT project_id, title FROM (
                       SELECT project_id, title,
                              ROW_NUMBER() OVER (
                                  PARTITION BY project_id
                                  ORDER BY created_at DESC, rowid DESC
                              ) AS rn
                       FROM journal_entries
                   ) WHERE rn = 1"""
            )
        }
        tasks = {
            row["project_id"]: int(row["count"])
            for row in connection.execute(
                """SELECT project_id, COUNT(*) AS count
                   FROM project_tasks WHERE status = 'open'
                   GROUP BY project_id"""
            )
        }
    return {
        project_id: LeftOff(
            last_seen=visits.get(project_id),
            last_note=notes.get(project_id),
            open_tasks=tasks.get(project_id, 0),
        )
        for project_id in set(visits) | set(notes) | set(tasks)
    }
