"""Tests for breezy_trace.services.visits: open/close visit records (schema v5)."""

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from breezy_trace.core.database import SCHEMA_VERSION, connect
from breezy_trace.services import visits

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def _register_project(db_path: Path, project_id: str = "p1") -> None:
    with connect(db_path) as connection, connection:
        connection.execute(
            "INSERT INTO projects (id, name, path, registered_at) VALUES (?, ?, ?, ?)",
            (
                project_id,
                "demo",
                str(db_path.parent / f"demo-{project_id}"),
                "2026-01-01T00:00:00+00:00",
            ),
        )


def test_begin_and_end_visit(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)

    visit_id = visits.begin_visit("p1", T0, db_path=db)
    rows = visits.list_visits("p1", db_path=db)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == visit_id
    assert row["opened_at_utc"] == "2026-12-01T09:00:00+00:00"
    assert row["closed_at_utc"] is None

    later = T0 + timedelta(minutes=46)
    assert visits.end_visit("p1", later, db_path=db) is True
    row = visits.list_visits("p1", db_path=db)[0]
    assert row["closed_at_utc"] == "2026-12-01T09:46:00+00:00"
    # A second close finds nothing open.
    assert visits.end_visit("p1", later, db_path=db) is False


def test_begin_visit_closes_a_stale_open_visit(tmp_path: Path) -> None:
    """A visit left open (crash) is closed at the next visit's opened_at."""
    db = tmp_path / "trace.sqlite3"
    _register_project(db)

    visits.begin_visit("p1", T0, db_path=db)
    second_open = T0 + timedelta(days=3)
    visits.begin_visit("p1", second_open, db_path=db)

    rows = visits.list_visits("p1", db_path=db)
    assert len(rows) == 2
    newest, oldest = rows[0], rows[1]
    assert newest["closed_at_utc"] is None
    assert newest["opened_at_utc"] == "2026-12-04T09:00:00+00:00"
    assert oldest["closed_at_utc"] == "2026-12-04T09:00:00+00:00"


def test_visits_are_per_project(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db, "p1")
    _register_project(db, "p2")

    visits.begin_visit("p1", T0, db_path=db)
    visits.begin_visit("p2", T0, db_path=db)
    assert len(visits.list_visits("p1", db_path=db)) == 1
    assert len(visits.list_visits("p2", db_path=db)) == 1
    assert len(visits.list_visits(db_path=db)) == 2


def test_list_visits_validates_limit(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    with pytest.raises(ValueError, match="at least 1"):
        visits.list_visits(limit=0, db_path=db)


def test_visits_cascade_on_project_delete(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    visits.begin_visit("p1", T0, db_path=db)
    with connect(db) as connection, connection:
        connection.execute("DELETE FROM projects WHERE id = 'p1'")
    assert visits.list_visits(db_path=db) == []


def test_visit_timestamps_are_utc_iso(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    plus2 = timezone(timedelta(hours=2))
    visits.begin_visit("p1", datetime(2026, 12, 1, 11, 0, tzinfo=plus2), db_path=db)
    row = visits.list_visits("p1", db_path=db)[0]
    assert row["opened_at_utc"] == "2026-12-01T09:00:00+00:00"


def test_connect_schema_version_is_current(tmp_path: Path) -> None:
    db = tmp_path / "fresh.sqlite3"
    with connect(db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        columns = {row[1] for row in connection.execute("PRAGMA table_info(visits)")}
        assert columns == {"id", "project_id", "opened_at_utc", "closed_at_utc"}
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "events" in tables
