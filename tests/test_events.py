"""Tests for breezy_trace.core.events: append-only timeline and provenance (ADR-002)."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from breezy_trace.core.database import SCHEMA_VERSION, connect
from breezy_trace.core.events import (
    list_events,
    record_event,
    restore_event,
    soft_delete_event,
)
from breezy_trace.core.models import Project
from breezy_trace.services import visits
from breezy_trace.services.journal import JournalStore

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def _register_project(db_path: Path, project_id: str = "p1") -> Project:
    project_path = str(db_path.parent / f"demo-{project_id}")
    with connect(db_path) as connection, connection:
        connection.execute(
            "INSERT INTO projects (id, name, path, registered_at) VALUES (?, ?, ?, ?)",
            (project_id, "demo", project_path, "2026-01-01T00:00:00+00:00"),
        )
    return Project(
        id=project_id,
        name="demo",
        path=project_path,
        registered_at="2026-01-01T00:00:00+00:00",
    )


def test_record_and_list_events(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)

    first = record_event(
        project.id,
        "note",
        "human:cli",
        "First",
        "body",
        ref="r1",
        meta={"k": 1},
        ts=T0,
        db_path=db,
    )
    second = record_event(
        project.id,
        "task",
        "agent:copilot",
        "Second",
        ts=T0 + timedelta(minutes=5),
        db_path=db,
    )

    rows = list_events(project_id=project.id, db_path=db)
    assert [row["id"] for row in rows] == [second, first]
    newest = rows[0]
    assert newest["kind"] == "task"
    assert newest["source"] == "agent:copilot"
    assert newest["ts_utc"] == "2026-12-01T09:05:00+00:00"
    assert json.loads(rows[1]["meta_json"]) == {"k": 1}
    assert rows[1]["ref"] == "r1"
    assert rows[1]["deleted_at"] is None


def test_list_events_filters(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    _register_project(db, "p2")

    record_event("p1", "note", "human:cli", "n", ts=T0, db_path=db)
    record_event("p1", "task", "human:tui", "t", ts=T0, db_path=db)
    record_event("p2", "note", "git", "g", ts=T0, db_path=db)

    assert len(list_events(project_id="p1", db_path=db)) == 2
    assert [r["kind"] for r in list_events(project_id="p1", kinds=["note"], db_path=db)] == ["note"]
    assert [r["source"] for r in list_events(project_id="p1", source="human:tui", db_path=db)] == [
        "human:tui"
    ]
    assert len(list_events(limit=1, db_path=db)) == 1


def test_list_events_hides_deleted_unless_asked(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)
    event_id = record_event(project.id, "note", "system", "gone", ts=T0, db_path=db)
    with connect(db) as connection, connection:
        connection.execute(
            "UPDATE events SET deleted_at = ? WHERE id = ?",
            ("2026-12-02T00:00:00+00:00", event_id),
        )
    assert list_events(project_id=project.id, db_path=db) == []
    assert len(list_events(project_id=project.id, include_deleted=True, db_path=db)) == 1


def test_record_event_validates(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    with pytest.raises(ValueError, match="kind"):
        record_event("p1", "  ", "system", "t", db_path=db)
    with pytest.raises(ValueError, match="source"):
        record_event("p1", "note", "robot", "t", db_path=db)
    with pytest.raises(ValueError, match="title"):
        record_event("p1", "note", "system", "  ", db_path=db)
    with pytest.raises(ValueError, match="timestamp"):
        record_event("p1", "note", "system", "t", ts="not a time", db_path=db)
    with pytest.raises(ValueError, match="at least 1"):
        list_events(limit=0, db_path=db)


def test_journal_writes_events_with_cli_source(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)
    store = JournalStore(db, source="human:cli")

    note_id = store.add_note(project, "A note", "details")
    task_id = store.add_task(project, "A task", "task details")
    assert store.complete_task(project, task_id) is True
    decision_id = store.add_decision(project, "A decision", "we chose x", "because y")

    rows = list_events(project_id=project.id, db_path=db)
    assert sorted(row["kind"] for row in rows) == [
        "decision",
        "note",
        "task",
        "task",
    ]
    by_ref: dict[str, list] = {}
    for row in rows:
        by_ref.setdefault(row["ref"], []).append(row)

    note_events = by_ref[note_id]
    assert len(note_events) == 1
    assert note_events[0]["source"] == "human:cli"
    assert note_events[0]["body"] == "details"

    decision_events = by_ref[decision_id]
    assert len(decision_events) == 1
    assert decision_events[0]["kind"] == "decision"
    assert json.loads(decision_events[0]["meta_json"])["context"] == "because y"

    # Creation and completion are two events sharing the task's ref.
    task_events = by_ref[task_id]
    assert len(task_events) == 2
    metas = [json.loads(row["meta_json"]) for row in task_events]
    assert {"status": "open"} in metas
    assert {"completed": True} in metas


def test_journal_tui_source_and_open_task_event(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)
    JournalStore(db, source="human:tui").add_note(project, "from tui")
    rows = list_events(project_id=project.id, db_path=db)
    assert rows[0]["source"] == "human:tui"


def test_complete_task_missing_records_nothing(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)
    store = JournalStore(db)
    assert store.complete_task(project, "no-such-task") is False
    assert list_events(project_id=project.id, kinds=["task"], db_path=db) == []


def test_visits_write_events(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)

    visits.begin_visit("p1", T0, db_path=db, source="human:tui")
    visits.end_visit("p1", T0 + timedelta(minutes=10), db_path=db, source="human:tui")

    rows = list_events(project_id="p1", kinds=["visit"], db_path=db)
    assert [row["title"] for row in rows] == ["Closed visit", "Opened project"]
    assert all(row["source"] == "human:tui" for row in rows)
    close = rows[0]
    assert json.loads(close["meta_json"])["duration_seconds"] == 600
    assert close["ref"] == rows[1]["ref"]


def test_stale_visit_close_is_marked_system(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    visits.begin_visit("p1", T0, db_path=db, source="human:tui")
    visits.begin_visit("p1", T0 + timedelta(days=1), db_path=db, source="human:tui")

    rows = list_events(project_id="p1", kinds=["visit"], db_path=db)
    auto = [r for r in rows if json.loads(r["meta_json"]).get("auto_closed")]
    assert len(auto) == 1
    assert auto[0]["source"] == "system"


def test_v5_database_backfills_events_and_backs_up(tmp_path: Path) -> None:
    """A v5 database gains events for existing rows plus a pre-migration backup."""
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)
    store = JournalStore(db)
    note_id = store.add_note(project, "old note")
    task_id = store.add_task(project, "old task")
    store.complete_task(project, task_id)
    decision_id = store.add_decision(project, "old decision", "chose y")
    visits.begin_visit("p1", T0, db_path=db)
    visits.end_visit("p1", T0 + timedelta(minutes=5), db_path=db)

    # Strip post-v5 objects to simulate a real v5 database, then migrate.
    with sqlite3.connect(db) as connection:
        connection.execute("DROP TABLE events")
        connection.execute("DROP TABLE IF EXISTS test_runs")
        connection.execute("ALTER TABLE projects DROP COLUMN remote_url")
        connection.execute("DROP TABLE focus_commits")
        connection.execute("DROP TABLE focus_sessions")
        for column in ("priority", "due", "origin"):
            connection.execute(f"ALTER TABLE project_tasks DROP COLUMN {column}")
        for column in ("status", "superseded_by", "superseded_at"):
            connection.execute(f"ALTER TABLE project_decisions DROP COLUMN {column}")
        connection.execute("ALTER TABLE journal_entries DROP COLUMN pinned")
        connection.execute("DROP TABLE IF EXISTS search_fts")
        for column in ("mtime_ns", "size_bytes"):
            connection.execute(f"ALTER TABLE code_indexed_files DROP COLUMN {column}")
        connection.execute("PRAGMA user_version = 5")

    with connect(db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        rows = connection.execute(
            "SELECT kind, source, ref, meta_json FROM events ORDER BY ts_utc"
        ).fetchall()

    backups = list(tmp_path.glob(f"trace.backup-v5-to-v{SCHEMA_VERSION}-*"))
    assert len(backups) == 1

    # Backfill covers: 1 note, task created + completed, 1 decision,
    # and visit open + close = 6 events, all honestly marked 'system'.
    assert sorted(row["kind"] for row in rows) == [
        "decision",
        "note",
        "task",
        "task",
        "visit",
        "visit",
    ]
    assert {row["source"] for row in rows} == {"system"}
    assert all(json.loads(row["meta_json"]).get("backfilled") for row in rows)
    refs = {row["ref"] for row in rows}
    assert {note_id, task_id, decision_id} <= refs
    completed = [
        row
        for row in rows
        if row["kind"] == "task" and json.loads(row["meta_json"]).get("completed")
    ]
    assert len(completed) == 1 and completed[0]["ref"] == task_id


def test_soft_delete_and_restore(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    project = _register_project(db)
    event_id = record_event(project.id, "note", "human:cli", "A note", db_path=db)
    assert len(list_events(project_id=project.id, db_path=db)) == 1

    assert soft_delete_event(event_id, db_path=db) is True
    # Hidden from default reads, still listed with include_deleted.
    assert list_events(project_id=project.id, db_path=db) == []
    rows = list_events(project_id=project.id, include_deleted=True, db_path=db)
    assert len(rows) == 1 and rows[0]["deleted_at"]
    # Idempotent: a second delete reports nothing changed.
    assert soft_delete_event(event_id, db_path=db) is False

    assert restore_event(event_id, db_path=db) is True
    assert len(list_events(project_id=project.id, db_path=db)) == 1
    assert restore_event(event_id, db_path=db) is False
    assert soft_delete_event("missing-id", db_path=db) is False
