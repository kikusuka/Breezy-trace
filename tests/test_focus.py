"""Tests for breezy_trace.services.focus: focus sessions (schema v7)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from breezy_trace.core.database import connect
from breezy_trace.core.events import list_events
from breezy_trace.services import focus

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


def _add_task(db_path: Path, task_id: str = "t1", project_id: str = "p1") -> None:
    with connect(db_path) as connection, connection:
        connection.execute(
            """INSERT INTO project_tasks (id, project_id, title, created_at)
               VALUES (?, ?, ?, ?)""",
            (task_id, project_id, "Ship it", "2026-12-01T08:00:00+00:00"),
        )


def test_start_and_end_focus(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)

    session_id = focus.start_focus("p1", intent="auth refactor", db_path=db, at=T0)
    row = focus.active_focus(db_path=db)
    assert row is not None
    assert row["id"] == session_id
    assert row["intent"] == "auth refactor"
    assert row["started_at_utc"] == "2026-12-01T09:00:00+00:00"

    ended = focus.end_focus(at=T0 + timedelta(minutes=42), db_path=db, source="human:tui")
    assert ended == session_id
    assert focus.active_focus(db_path=db) is None
    row = focus.list_focus("p1", db_path=db)[0]
    assert row["ended_at_utc"] == "2026-12-01T09:42:00+00:00"
    # Ending again finds nothing open.
    assert focus.end_focus(db_path=db) is None


def test_only_one_session_open_globally(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db, "p1")
    _register_project(db, "p2")

    focus.start_focus("p1", db_path=db, at=T0)
    with pytest.raises(ValueError, match="already open"):
        focus.start_focus("p2", db_path=db, at=T0)


def test_unknown_project_rejected(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    with pytest.raises(ValueError, match="not registered"):
        focus.start_focus("ghost", db_path=db, at=T0)


def test_task_link_must_belong_to_project(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db, "p1")
    _register_project(db, "p2")
    _add_task(db, "t1", "p1")

    focus.start_focus("p1", task_id="t1", db_path=db, at=T0)
    focus.end_focus(db_path=db)
    with pytest.raises(ValueError, match="does not belong"):
        focus.start_focus("p2", task_id="t1", db_path=db, at=T0)


def test_focus_events_on_the_timeline(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)

    focus.start_focus("p1", intent="polish", db_path=db, at=T0, source="human:cli")
    focus.end_focus(at=T0 + timedelta(minutes=30), db_path=db, source="human:cli")

    events = list_events("p1", kinds=["focus"], db_path=db)
    assert len(events) == 2
    metas = [json.loads(event["meta_json"]) for event in events]
    assert {meta["phase"] for meta in metas} == {"start", "end"}
    end = next(e for e, meta in zip(events, metas, strict=True) if meta["phase"] == "end")
    assert "30m" in end["title"]
    assert end["source"] == "human:cli"


def test_list_focus_orders_and_limits(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)

    for index in range(3):
        session_id = focus.start_focus("p1", db_path=db, at=T0 + timedelta(hours=index))
        focus.end_focus(session_id, at=T0 + timedelta(hours=index, minutes=10), db_path=db)

    rows = focus.list_focus("p1", limit=2, db_path=db)
    assert len(rows) == 2
    assert rows[0]["started_at_utc"] > rows[1]["started_at_utc"]
    assert len(focus.list_focus("p1", db_path=db)) == 3
    assert focus.list_focus("p2", db_path=db) == []


def test_list_focus_validates_limit(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    with pytest.raises(ValueError, match="at least 1"):
        focus.list_focus(limit=0, db_path=db)


def test_focus_sessions_cascade_on_project_delete(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    focus.start_focus("p1", db_path=db, at=T0)
    with connect(db) as connection, connection:
        connection.execute("DELETE FROM projects WHERE id = 'p1'")
    assert focus.list_focus(db_path=db) == []


def test_open_session_survives_in_active_focus(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    assert focus.active_focus(db_path=db) is None
    session_id = focus.start_focus("p1", db_path=db, at=T0)
    row = focus.active_focus(db_path=db)
    assert row["id"] == session_id
    # end_focus with no id closes whichever session is open.
    assert focus.end_focus(db_path=db) == session_id


def test_link_commits_stores_and_counts(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    session_id = focus.start_focus("p1", db_path=db, at=T0)
    focus.end_focus(at=T0 + timedelta(minutes=30), db_path=db)

    commits = [
        {"sha": "abc123", "subject": "first", "committed_at": "2026-12-01T09:10:00+00:00"},
        {"sha": "def456", "subject": "second", "committed_at": "2026-12-01T09:20:00+00:00"},
    ]
    assert focus.link_commits(session_id, commits, db_path=db) == 2
    rows = focus.session_commits(session_id, db_path=db)
    assert [row["sha"] for row in rows] == ["abc123", "def456"]
    assert focus.list_focus("p1", db_path=db)[0]["commit_count"] == 2


def test_link_commits_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    session_id = focus.start_focus("p1", db_path=db, at=T0)
    focus.end_focus(db_path=db)
    commits = [{"sha": "abc123", "subject": "first", "committed_at": ""}]

    assert focus.link_commits(session_id, commits, db_path=db) == 1
    assert focus.link_commits(session_id, commits, db_path=db) == 0
    assert len(focus.session_commits(session_id, db_path=db)) == 1


def test_link_commits_rejects_unknown_session(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    with pytest.raises(ValueError, match="not found"):
        focus.link_commits("ghost", [{"sha": "x"}], db_path=db)


def test_link_session_commits_uses_the_session_window(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    session_id = focus.start_focus("p1", db_path=db, at=T0)
    focus.end_focus(at=T0 + timedelta(minutes=30), db_path=db)

    seen: list[tuple[Path, str, str]] = []

    def fetcher(path: Path, start: str, end: str):
        seen.append((path, start, end))
        return [{"sha": "abc123", "subject": "s", "committed_at": ""}]

    added = focus.link_session_commits(session_id, fetcher, db_path=db)
    assert added == 1
    path, start, end = seen[0]
    assert path == Path(db.parent / "demo-p1")
    assert start == "2026-12-01T09:00:00+00:00"
    assert end == "2026-12-01T09:30:00+00:00"


def test_link_session_commits_skips_open_sessions(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    session_id = focus.start_focus("p1", db_path=db, at=T0)

    def fetcher(path: Path, start: str, end: str):  # pragma: no cover - must not run
        raise AssertionError("fetcher called for an open session")

    assert focus.link_session_commits(session_id, fetcher, db_path=db) == 0


def test_focus_commits_cascade_on_project_delete(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register_project(db)
    session_id = focus.start_focus("p1", db_path=db, at=T0)
    focus.end_focus(db_path=db)
    focus.link_commits(session_id, [{"sha": "abc123", "subject": "s"}], db_path=db)

    with connect(db) as connection, connection:
        connection.execute("DELETE FROM projects WHERE id = 'p1'")
    assert focus.list_focus(db_path=db) == []
    with connect(db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM focus_commits").fetchone()[0] == 0
