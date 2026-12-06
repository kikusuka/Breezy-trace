"""Project journal, task, and decision operations."""

import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from breezy_trace.core.config import database_path
from breezy_trace.core.database import connect
from breezy_trace.core.events import record_event
from breezy_trace.core.models import Project
from breezy_trace.core.time import iso_utc, parse_timestamp, utc_now


def _stamp(value: datetime | str | None) -> str:
    """ISO timestamp for ``value``; ``None`` means right now (ADR-003)."""
    moment = parse_timestamp(value) or utc_now()
    return iso_utc(moment)


TASK_PRIORITIES = ("high", "normal", "low")
_PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}


def _check_priority(priority: str) -> str:
    priority = priority.strip().lower() or "normal"
    if priority not in TASK_PRIORITIES:
        raise ValueError("Task priority must be 'high', 'normal' or 'low'.")
    return priority


def _check_due(due: str | None) -> str | None:
    """A due date is an ISO ``YYYY-MM-DD`` day; anything else is rejected."""
    if due is None:
        return None
    due = due.strip()
    if not due:
        return None
    try:
        date.fromisoformat(due)
    except ValueError:
        raise ValueError("Task due date must be YYYY-MM-DD.") from None
    return due


class JournalStore:
    """Persist human-authored project context in the local SQLite database."""

    def __init__(self, db_path: Path | None = None, source: str = "human:cli") -> None:
        self.db_path = db_path or database_path()
        self._source = source

    def _project(self, project: Project) -> None:
        with closing(connect(self.db_path)) as connection, connection:
            exists = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?", (project.id,)
            ).fetchone()
        if not exists:
            raise ValueError("Project is not registered in this Breezy Trace database.")

    def add_note(
        self, project: Project, title: str, body: str = "", *, at: datetime | str | None = None
    ) -> str:
        title = title.strip()
        if not title:
            raise ValueError("A journal entry needs a title.")
        self._project(project)
        entry_id, now = str(uuid.uuid4()), _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            connection.execute(
                """INSERT INTO journal_entries
                   (id, project_id, title, body, entry_type, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'note', ?, ?)""",
                (entry_id, project.id, title, body, now, now),
            )
            record_event(
                project.id,
                "note",
                self._source,
                title,
                body,
                ref=entry_id,
                ts=now,
                connection=connection,
            )
        return entry_id

    def list_entries(
        self,
        project: Project,
        limit: int = 20,
        *,
        pinned: bool | None = None,
    ) -> list[sqlite3.Row]:
        self._project(project)
        if limit < 1:
            raise ValueError("Limit must be at least 1.")
        query = """SELECT id, title, body, entry_type, created_at, updated_at, pinned
                   FROM journal_entries WHERE project_id = ?"""
        params: list[str | int] = [project.id]
        if pinned is not None:
            query += " AND pinned = ?"
            params.append(1 if pinned else 0)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(limit)
        with closing(connect(self.db_path)) as connection, connection:
            return connection.execute(query, params).fetchall()

    def update_note(
        self,
        project: Project,
        entry_id: str,
        *,
        title: str | None = None,
        body: str | None = None,
        at: datetime | str | None = None,
    ) -> bool:
        """Edit a note's title/body; ``None`` leaves a field unchanged."""
        self._project(project)
        edits = {}
        if title is not None:
            title = title.strip()
            if not title:
                raise ValueError("A journal entry needs a title.")
            edits["title"] = title
        if body is not None:
            edits["body"] = body
        if not edits:
            return False
        now = _stamp(at)
        assignments = ", ".join(f"{key} = ?" for key in edits) + ", updated_at = ?"
        with closing(connect(self.db_path)) as connection, connection:
            row = connection.execute(
                f"""UPDATE journal_entries SET {assignments}
                    WHERE id = ? AND project_id = ? RETURNING title""",
                (*edits.values(), now, entry_id, project.id),
            ).fetchone()
            if row is None:
                return False
            record_event(
                project.id,
                "note",
                self._source,
                row["title"],
                "",
                ref=entry_id,
                meta={"edited": True},
                ts=now,
                connection=connection,
            )
        return True

    def set_note_pinned(
        self, project: Project, entry_id: str, pinned: bool, *, at: datetime | str | None = None
    ) -> bool:
        """Pin or unpin a note; pinned notes surface in the Journal tab."""
        self._project(project)
        now = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            row = connection.execute(
                """UPDATE journal_entries SET pinned = ?
                   WHERE id = ? AND project_id = ? RETURNING title""",
                (1 if pinned else 0, entry_id, project.id),
            ).fetchone()
            if row is None:
                return False
            record_event(
                project.id,
                "note",
                self._source,
                row["title"],
                "",
                ref=entry_id,
                meta={"pinned": pinned},
                ts=now,
                connection=connection,
            )
        return True

    def add_task(
        self,
        project: Project,
        title: str,
        details: str = "",
        *,
        priority: str = "normal",
        due: str | None = None,
        origin: str = "manual",
        at: datetime | str | None = None,
    ) -> str:
        title = title.strip()
        if not title:
            raise ValueError("A task needs a title.")
        priority, due_day = _check_priority(priority), _check_due(due)
        self._project(project)
        task_id = str(uuid.uuid4())
        now = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            connection.execute(
                """INSERT INTO project_tasks
                   (id, project_id, title, details, status, created_at,
                    priority, due, origin)
                   VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?)""",
                (task_id, project.id, title, details, now, priority, due_day, origin),
            )
            record_event(
                project.id,
                "task",
                self._source,
                title,
                details,
                ref=task_id,
                meta={"status": "open"},
                ts=now,
                connection=connection,
            )
        return task_id

    def list_tasks(self, project: Project, status: str | None = None) -> list[sqlite3.Row]:
        self._project(project)
        if status not in (None, "open", "done"):
            raise ValueError("Task status must be 'open', 'done', or omitted.")
        query = """SELECT id, title, details, status, created_at, completed_at,
                          priority, due, origin
                   FROM project_tasks WHERE project_id = ?"""
        params: list[str] = [project.id]
        if status:
            query += " AND status = ?"
            params.append(status)
        with closing(connect(self.db_path)) as connection, connection:
            rows = connection.execute(query, params).fetchall()
        # Open work leads, highest priority first then longest waiting;
        # finished work follows, most recently completed first.
        open_rows = sorted(
            (row for row in rows if row["status"] == "open"),
            key=lambda row: (_PRIORITY_RANK.get(row["priority"], 1), row["created_at"]),
        )
        done_rows = sorted(
            (row for row in rows if row["status"] != "open"),
            key=lambda row: row["completed_at"] or "",
            reverse=True,
        )
        return open_rows + done_rows

    def complete_task(
        self, project: Project, task_id: str, *, at: datetime | str | None = None
    ) -> bool:
        self._project(project)
        completed = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            row = connection.execute(
                """UPDATE project_tasks SET status = 'done', completed_at = ?
                   WHERE id = ? AND project_id = ? AND status != 'done'
                   RETURNING title""",
                (completed, task_id, project.id),
            ).fetchone()
            if row is None:
                return False
            record_event(
                project.id,
                "task",
                self._source,
                row["title"],
                ref=task_id,
                meta={"completed": True},
                ts=completed,
                connection=connection,
            )
        return True

    def reopen_task(
        self, project: Project, task_id: str, *, at: datetime | str | None = None
    ) -> bool:
        """Move a done task back to open; ``completed_at`` is cleared."""
        self._project(project)
        reopened = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            row = connection.execute(
                """UPDATE project_tasks SET status = 'open', completed_at = NULL
                   WHERE id = ? AND project_id = ? AND status = 'done'
                   RETURNING title""",
                (task_id, project.id),
            ).fetchone()
            if row is None:
                return False
            record_event(
                project.id,
                "task",
                self._source,
                row["title"],
                ref=task_id,
                meta={"reopened": True},
                ts=reopened,
                connection=connection,
            )
        return True

    def _decision(self, connection, project: Project, decision_id: str):
        """Fetch one decision row scoped to ``project`` (inside a transaction)."""
        return connection.execute(
            """SELECT id, title, status FROM project_decisions
               WHERE id = ? AND project_id = ?""",
            (decision_id, project.id),
        ).fetchone()

    def add_decision(
        self,
        project: Project,
        title: str,
        decision: str,
        context: str = "",
        *,
        supersedes: str | None = None,
        at: datetime | str | None = None,
    ) -> str:
        title, decision = title.strip(), decision.strip()
        if not title or not decision:
            raise ValueError("A decision needs both a title and a decision.")
        self._project(project)
        now = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            if supersedes is not None:
                old = self._decision(connection, project, supersedes)
                if old is None:
                    raise ValueError("No such decision in this project.")
                if old["status"] != "active":
                    raise ValueError("That decision is already superseded.")
            decision_id = str(uuid.uuid4())
            connection.execute(
                """INSERT INTO project_decisions
                   (id, project_id, title, context, decision, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (decision_id, project.id, title, context, decision, now),
            )
            meta = {"context": context}
            if supersedes is not None:
                connection.execute(
                    """UPDATE project_decisions
                       SET status = 'superseded', superseded_by = ?, superseded_at = ?
                       WHERE id = ?""",
                    (decision_id, now, supersedes),
                )
                meta["supersedes"] = supersedes
                record_event(
                    project.id,
                    "decision",
                    self._source,
                    old["title"],
                    "",
                    ref=supersedes,
                    meta={"superseded": True, "superseded_by": decision_id},
                    ts=now,
                    connection=connection,
                )
            record_event(
                project.id,
                "decision",
                self._source,
                title,
                decision,
                ref=decision_id,
                meta=meta,
                ts=now,
                connection=connection,
            )
        return decision_id

    def supersede_decision(
        self,
        project: Project,
        decision_id: str,
        replacement_id: str,
        *,
        at: datetime | str | None = None,
    ) -> bool:
        """Mark ``decision_id`` superseded by the already-recorded ``replacement_id``."""
        self._project(project)
        now = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            old = self._decision(connection, project, decision_id)
            new = self._decision(connection, project, replacement_id)
            if (
                old is None
                or new is None
                or decision_id == replacement_id
                or old["status"] != "active"
                or new["status"] != "active"
            ):
                return False
            connection.execute(
                """UPDATE project_decisions
                   SET status = 'superseded', superseded_by = ?, superseded_at = ?
                   WHERE id = ?""",
                (replacement_id, now, decision_id),
            )
            record_event(
                project.id,
                "decision",
                self._source,
                old["title"],
                "",
                ref=decision_id,
                meta={"superseded": True, "superseded_by": replacement_id},
                ts=now,
                connection=connection,
            )
        return True

    def reinstate_decision(
        self, project: Project, decision_id: str, *, at: datetime | str | None = None
    ) -> bool:
        """Move a superseded decision back to active, clearing the link."""
        self._project(project)
        now = _stamp(at)
        with closing(connect(self.db_path)) as connection, connection:
            row = connection.execute(
                """UPDATE project_decisions
                   SET status = 'active', superseded_by = NULL, superseded_at = NULL
                   WHERE id = ? AND project_id = ? AND status = 'superseded'
                   RETURNING title""",
                (decision_id, project.id),
            ).fetchone()
            if row is None:
                return False
            record_event(
                project.id,
                "decision",
                self._source,
                row["title"],
                "",
                ref=decision_id,
                meta={"reinstated": True},
                ts=now,
                connection=connection,
            )
        return True

    def list_decisions(
        self,
        project: Project,
        limit: int = 20,
        status: str | None = None,
    ) -> list[sqlite3.Row]:
        self._project(project)
        if limit < 1:
            raise ValueError("Limit must be at least 1.")
        if status not in (None, "active", "superseded"):
            raise ValueError("Decision status must be 'active', 'superseded', or omitted.")
        query = """SELECT id, title, context, decision, created_at,
                          status, superseded_by, superseded_at
                   FROM project_decisions WHERE project_id = ?"""
        params: list[str] = [project.id]
        if status:
            query += " AND status = ?"
            params.append(status)
        with closing(connect(self.db_path)) as connection, connection:
            rows = connection.execute(query, params).fetchall()
        # Active decisions lead, newest first; superseded history follows,
        # most recently superseded first.
        active = sorted(
            (row for row in rows if row["status"] == "active"),
            key=lambda row: row["created_at"],
            reverse=True,
        )
        superseded = sorted(
            (row for row in rows if row["status"] != "active"),
            key=lambda row: row["superseded_at"] or row["created_at"],
            reverse=True,
        )
        return (active + superseded)[:limit]

    def recent_open_tasks(self, limit: int = 6) -> list[sqlite3.Row]:
        """Newest open tasks across every registered project (for the lobby)."""
        with closing(connect(self.db_path)) as connection, connection:
            return connection.execute(
                """SELECT t.title, t.created_at, p.name AS project_name
                   FROM project_tasks t JOIN projects p ON p.id = t.project_id
                   WHERE t.status = 'open'
                   ORDER BY t.created_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()

    def count_open_tasks(self) -> int:
        with closing(connect(self.db_path)) as connection, connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM project_tasks WHERE status = 'open'"
            ).fetchone()
        return int(row["count"])

    def totals(self) -> dict[str, int]:
        """Counts across every registered project, for the lobby."""
        with closing(connect(self.db_path)) as connection, connection:

            def count(sql: str) -> int:
                return int(connection.execute(sql).fetchone()[0])

            return {
                "notes": count("SELECT COUNT(*) FROM journal_entries"),
                "open_tasks": count("SELECT COUNT(*) FROM project_tasks WHERE status = 'open'"),
                "done_tasks": count("SELECT COUNT(*) FROM project_tasks WHERE status = 'done'"),
                "decisions": count("SELECT COUNT(*) FROM project_decisions"),
            }

    def search_all(self, query: str, limit: int = 40) -> list[sqlite3.Row]:
        """Case-insensitive text search over notes, tasks and decisions in every project."""
        query = query.strip()
        if not query:
            return []
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        with closing(connect(self.db_path)) as connection, connection:
            return connection.execute(
                r"""
                SELECT 'note' AS kind, e.title AS title, e.body AS detail,
                       e.created_at AS created_at, p.name AS project_name, '' AS status
                  FROM journal_entries e JOIN projects p ON p.id = e.project_id
                 WHERE e.title LIKE ?1 ESCAPE '\' OR e.body LIKE ?1 ESCAPE '\'
                UNION ALL
                SELECT 'task', t.title, t.details, t.created_at, p.name, t.status
                  FROM project_tasks t JOIN projects p ON p.id = t.project_id
                 WHERE t.title LIKE ?1 ESCAPE '\' OR t.details LIKE ?1 ESCAPE '\'
                UNION ALL
                SELECT 'decision', d.title,
                       d.decision || CASE WHEN d.context <> '' THEN ' - ' || d.context ELSE '' END,
                       d.created_at, p.name, ''
                  FROM project_decisions d JOIN projects p ON p.id = d.project_id
                 WHERE d.title LIKE ?1 ESCAPE '\' OR d.decision LIKE ?1 ESCAPE '\'
                    OR d.context LIKE ?1 ESCAPE '\'
                ORDER BY created_at DESC LIMIT ?2
                """,
                (pattern, limit),
            ).fetchall()

    def activity_since(self, project: Project, since: str) -> dict[str, list[sqlite3.Row]]:
        """Notes, decisions and completed tasks recorded for ``project`` since the ISO time."""
        with closing(connect(self.db_path)) as connection, connection:
            return {
                "notes": connection.execute(
                    "SELECT title, created_at FROM journal_entries "
                    "WHERE project_id = ? AND created_at >= ? ORDER BY created_at",
                    (project.id, since),
                ).fetchall(),
                "decisions": connection.execute(
                    "SELECT title, decision, created_at FROM project_decisions "
                    "WHERE project_id = ? AND created_at >= ? ORDER BY created_at",
                    (project.id, since),
                ).fetchall(),
                "done": connection.execute(
                    "SELECT title, completed_at FROM project_tasks "
                    "WHERE project_id = ? AND status = 'done' AND completed_at >= ? "
                    "ORDER BY completed_at",
                    (project.id, since),
                ).fetchall(),
            }

    def project_counts(self, project: Project) -> dict[str, int]:
        """What removing ``project`` from Trace would delete from the database."""
        with closing(connect(self.db_path)) as connection, connection:

            def count(sql: str) -> int:
                return int(connection.execute(sql, (project.id,)).fetchone()[0])

            return {
                "notes": count("SELECT COUNT(*) FROM journal_entries WHERE project_id = ?"),
                "open_tasks": count(
                    "SELECT COUNT(*) FROM project_tasks WHERE project_id = ? AND status = 'open'"
                ),
                "done_tasks": count(
                    "SELECT COUNT(*) FROM project_tasks WHERE project_id = ? AND status = 'done'"
                ),
                "decisions": count("SELECT COUNT(*) FROM project_decisions WHERE project_id = ?"),
            }
