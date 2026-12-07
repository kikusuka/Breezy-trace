"""Project journal, task, and decision operations."""

import re
import sqlite3
import uuid
from collections.abc import Iterable
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from breezy_trace.core.config import database_path
from breezy_trace.core.database import SEARCH_FTS_BACKFILL, connect
from breezy_trace.core.events import record_event
from breezy_trace.core.models import Project
from breezy_trace.core.time import iso_utc, parse_timestamp, utc_now

SEARCH_KINDS = ("note", "task", "decision")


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


def _fts_ready(connection: sqlite3.Connection) -> bool:
    """True when the FTS5 index exists (builds without FTS5 keep LIKE search)."""
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'search_fts'"
        ).fetchone()
        is not None
    )


def _fts_sync(
    connection: sqlite3.Connection,
    kind: str,
    ref: str,
    project_id: str,
    title: str,
    body: str,
    status: str,
    created_at: str,
) -> None:
    """Replace one document in the FTS index inside the caller's transaction."""
    if not _fts_ready(connection):
        return
    connection.execute("DELETE FROM search_fts WHERE kind = ? AND ref = ?", (kind, ref))
    connection.execute(
        """INSERT INTO search_fts (kind, ref, project_id, title, body, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (kind, ref, project_id, title, body, status, created_at),
    )


def _fts_match_query(query: str) -> str | None:
    """Turn free text into an FTS5 MATCH expression, or None when nothing is searchable.

    Each word becomes a quoted prefix term ANDed with the rest, so "pick"
    still finds "Picker" like the old substring search did. Queries with no
    word characters at all (e.g. "%") return None and take the LIKE path.
    """
    tokens = re.findall(r"\w+", query, flags=re.UNICODE)
    if not tokens:
        return None
    return " AND ".join(f'"{token}"*' for token in tokens)


def parse_search_filter(text: str) -> tuple[list[str] | None, str | None]:
    """Parse a TUI narrow filter like ``kind:task project:demo``.

    Returns ``(kinds, project)``; unrecognized or incomplete tokens are
    ignored rather than rejected, matching the forgiving palette style.
    """
    kinds: list[str] = []
    project = None
    for token in text.split():
        key, _, value = token.partition(":")
        value = value.strip()
        if not value:
            continue
        if key == "kind" and value in SEARCH_KINDS:
            kinds.append(value)
        elif key == "project":
            project = value
    return kinds or None, project


def _decision_body(decision: str, context: str) -> str:
    """The searchable body of a decision row (decision text plus its context)."""
    return decision + (f" - {context}" if context else "")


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
            _fts_sync(connection, "note", entry_id, project.id, title, body, "", now)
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
                    WHERE id = ? AND project_id = ?
                    RETURNING title, body, created_at""",
                (*edits.values(), now, entry_id, project.id),
            ).fetchone()
            if row is None:
                return False
            _fts_sync(
                connection,
                "note",
                entry_id,
                project.id,
                row["title"],
                row["body"],
                "",
                row["created_at"],
            )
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
            _fts_sync(connection, "task", task_id, project.id, title, details, "open", now)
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
                   RETURNING title, details, created_at""",
                (completed, task_id, project.id),
            ).fetchone()
            if row is None:
                return False
            _fts_sync(
                connection,
                "task",
                task_id,
                project.id,
                row["title"],
                row["details"],
                "done",
                row["created_at"],
            )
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
                   RETURNING title, details, created_at""",
                (task_id, project.id),
            ).fetchone()
            if row is None:
                return False
            _fts_sync(
                connection,
                "task",
                task_id,
                project.id,
                row["title"],
                row["details"],
                "open",
                row["created_at"],
            )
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
            """SELECT id, title, context, decision, created_at, status
               FROM project_decisions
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
            _fts_sync(
                connection,
                "decision",
                decision_id,
                project.id,
                title,
                _decision_body(decision, context),
                "active",
                now,
            )
            meta = {"context": context}
            if supersedes is not None:
                connection.execute(
                    """UPDATE project_decisions
                       SET status = 'superseded', superseded_by = ?, superseded_at = ?
                       WHERE id = ?""",
                    (decision_id, now, supersedes),
                )
                _fts_sync(
                    connection,
                    "decision",
                    supersedes,
                    project.id,
                    old["title"],
                    _decision_body(old["decision"], old["context"]),
                    "superseded",
                    old["created_at"],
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
            _fts_sync(
                connection,
                "decision",
                decision_id,
                project.id,
                old["title"],
                _decision_body(old["decision"], old["context"]),
                "superseded",
                old["created_at"],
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
                   RETURNING title, context, decision, created_at""",
                (decision_id, project.id),
            ).fetchone()
            if row is None:
                return False
            _fts_sync(
                connection,
                "decision",
                decision_id,
                project.id,
                row["title"],
                _decision_body(row["decision"], row["context"]),
                "active",
                row["created_at"],
            )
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

    def rebuild_search_index(self) -> int:
        """Rebuild the FTS index from the source tables; returns document count.

        Returns 0 on builds without FTS5, where search uses LIKE instead.
        """
        with closing(connect(self.db_path)) as connection, connection:
            if not _fts_ready(connection):
                return 0
            connection.execute("DELETE FROM search_fts")
            connection.executescript(SEARCH_FTS_BACKFILL)
            return connection.execute("SELECT COUNT(*) FROM search_fts").fetchone()[0]

    def search_all(
        self,
        query: str,
        limit: int = 40,
        *,
        kinds: Iterable[str] | None = None,
        project: str | None = None,
    ) -> list[sqlite3.Row]:
        """Case-insensitive text search over notes, tasks and decisions.

        Uses the FTS5 index when available — prefix terms ANDed per word,
        ranked by bm25 with title matches boosted — and falls back to the
        original substring LIKE scan for punctuation-only queries or builds
        without FTS5. ``kinds`` narrows to a subset of note/task/decision and
        ``project`` matches a project id or name (case-insensitive).
        """
        query = query.strip()
        if not query:
            return []
        if limit < 1:
            raise ValueError("Limit must be at least 1.")
        kind_list = list(dict.fromkeys(kinds)) if kinds else []
        if bad := [kind for kind in kind_list if kind not in SEARCH_KINDS]:
            raise ValueError(f"Unknown search kind: {bad[0]}")
        project = project.strip() if project else None
        with closing(connect(self.db_path)) as connection:
            match = _fts_match_query(query)
            if match is not None and _fts_ready(connection):
                return self._search_fts(connection, match, kind_list, project, limit)
            return self._search_like(connection, query, kind_list, project, limit)

    @staticmethod
    def _filter_clauses(
        kind_expr: str,
        pid_expr: str,
        pname_expr: str,
        kind_list: list[str],
        project: str | None,
    ) -> tuple[str, list[str]]:
        """Shared WHERE fragments for the FTS and LIKE search paths."""
        clauses: list[str] = []
        params: list[str] = []
        if kind_list:
            clauses.append(f"{kind_expr} IN ({', '.join('?' * len(kind_list))})")
            params.extend(kind_list)
        if project:
            clauses.append(f"({pid_expr} = ? OR {pname_expr} = ? COLLATE NOCASE)")
            params.extend([project, project])
        return (" AND " + " AND ".join(clauses)) if clauses else "", params

    def _search_fts(
        self,
        connection: sqlite3.Connection,
        match: str,
        kind_list: list[str],
        project: str | None,
        limit: int,
    ) -> list[sqlite3.Row]:
        where, params = self._filter_clauses(
            "search_fts.kind", "search_fts.project_id", "p.name", kind_list, project
        )
        return connection.execute(
            f"""SELECT search_fts.kind AS kind, search_fts.ref AS ref,
                       search_fts.title AS title, search_fts.body AS detail,
                       search_fts.created_at AS created_at,
                       p.name AS project_name, search_fts.status AS status,
                       snippet(search_fts, 4, '', '', ' … ', 12) AS snippet
                FROM search_fts JOIN projects p ON p.id = search_fts.project_id
                WHERE search_fts MATCH ?{where}
                ORDER BY bm25(search_fts, 0.0, 0.0, 0.0, 10.0, 1.0, 0.0, 0.0),
                         search_fts.created_at DESC
                LIMIT ?""",
            (match, *params, limit),
        ).fetchall()

    def _search_like(
        self,
        connection: sqlite3.Connection,
        query: str,
        kind_list: list[str],
        project: str | None,
        limit: int,
    ) -> list[sqlite3.Row]:
        """The original substring scan, kept for punctuation-only queries and
        builds without FTS5. Same row shape as the FTS path."""
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        like_counts = {"note": 2, "task": 2, "decision": 3}
        branches = {
            "note": """SELECT 'note' AS kind, e.id AS ref, e.project_id AS project_id,
                              e.title AS title, e.body AS detail, e.created_at AS created_at,
                              p.name AS project_name, '' AS status, '' AS snippet
                       FROM journal_entries e JOIN projects p ON p.id = e.project_id
                       WHERE e.title LIKE ? ESCAPE '\\' OR e.body LIKE ? ESCAPE '\\'""",
            "task": """SELECT 'task' AS kind, t.id AS ref, t.project_id AS project_id,
                              t.title AS title, t.details AS detail, t.created_at AS created_at,
                              p.name AS project_name, t.status AS status, '' AS snippet
                       FROM project_tasks t JOIN projects p ON p.id = t.project_id
                       WHERE t.title LIKE ? ESCAPE '\\' OR t.details LIKE ? ESCAPE '\\'""",
            "decision": """SELECT 'decision' AS kind, d.id AS ref, d.project_id AS project_id,
                              d.title AS title,
                              d.decision || CASE WHEN d.context <> ''
                                  THEN ' - ' || d.context ELSE '' END AS detail,
                              d.created_at AS created_at, p.name AS project_name,
                              d.status AS status, '' AS snippet
                       FROM project_decisions d JOIN projects p ON p.id = d.project_id
                       WHERE d.title LIKE ? ESCAPE '\\' OR d.decision LIKE ? ESCAPE '\\'
                          OR d.context LIKE ? ESCAPE '\\'""",
        }
        active = [kind for kind in SEARCH_KINDS if not kind_list or kind in kind_list]
        sql = " UNION ALL ".join(branches[kind] for kind in active)
        like_params = [pattern] * sum(like_counts[kind] for kind in active)
        where, filter_params = self._filter_clauses(
            "x.kind", "x.project_id", "x.project_name", kind_list, project
        )
        return connection.execute(
            f"SELECT * FROM ({sql}) AS x{where} ORDER BY created_at DESC LIMIT ?",
            (*like_params, *filter_params, limit),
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

    def decisions_superseded_since(self, project: Project, since: str) -> list[sqlite3.Row]:
        """Decisions superseded for ``project`` at or after the ISO time ``since``."""
        self._project(project)
        with closing(connect(self.db_path)) as connection, connection:
            return connection.execute(
                "SELECT title, decision, superseded_at FROM project_decisions "
                "WHERE project_id = ? AND status = 'superseded' AND superseded_at >= ? "
                "ORDER BY superseded_at",
                (project.id, since),
            ).fetchall()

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
