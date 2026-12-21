import sqlite3
from pathlib import Path

import pytest

from breezy_trace.core.database import SCHEMA_VERSION, connect


def _make_legacy_database(path: Path, version: int) -> None:
    """Create a populated current database, then remove later schema objects."""
    connection = connect(path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO projects (id, name, path, registered_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "project-1",
                    "preserved",
                    str(path.parent / "preserved-project"),
                    "2026-01-01T00:00:00",
                ),
            )
            connection.execute(
                """
                INSERT INTO journal_entries
                    (id, project_id, title, body, entry_type, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "note-1",
                    "project-1",
                    "Keep this",
                    "Original journal data",
                    "note",
                    "2026-01-01T00:00:00",
                    "2026-01-01T00:00:00",
                ),
            )
    finally:
        connection.close()

    with sqlite3.connect(path) as connection:
        if version < 16:
            connection.execute("DROP TABLE IF EXISTS usage_log")
        if version < 15:
            connection.execute("ALTER TABLE projects DROP COLUMN remote_url")
        if version < 14:
            connection.execute("DROP TABLE IF EXISTS test_runs")
        if version < 13:
            for column in ("mtime_ns", "size_bytes"):
                connection.execute(f"ALTER TABLE code_indexed_files DROP COLUMN {column}")
        if version < 12:
            connection.execute("DROP TABLE IF EXISTS search_fts")
        if version < 11:
            connection.execute("ALTER TABLE journal_entries DROP COLUMN pinned")
        if version < 10:
            for column in ("status", "superseded_by", "superseded_at"):
                connection.execute(f"ALTER TABLE project_decisions DROP COLUMN {column}")
        if version < 9:
            for column in ("priority", "due", "origin"):
                connection.execute(f"ALTER TABLE project_tasks DROP COLUMN {column}")
        if version < 8:
            connection.execute("DROP TABLE focus_commits")
        if version < 7:
            connection.execute("DROP TABLE focus_sessions")
        if version < 6:
            connection.execute("DROP TABLE events")
        if version < 5:
            connection.execute("DROP TABLE visits")
        if version < 4:
            connection.execute("DROP INDEX idx_code_symbols_project_language")
            connection.execute("DROP INDEX idx_code_imports_project_language")
            for table in ("code_indexed_files", "code_symbols", "code_imports"):
                connection.execute(f"ALTER TABLE {table} DROP COLUMN language")
        if version < 3:
            for table in ("code_indexed_files", "code_symbols", "code_imports"):
                connection.execute(f"DROP TABLE {table}")
        if version < 2:
            connection.execute("DROP TABLE file_activity_state")
        connection.execute(f"PRAGMA user_version = {version}")


@pytest.mark.parametrize("old_version", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])
def test_existing_database_migrates_to_current_schema(tmp_path: Path, old_version: int) -> None:
    path = tmp_path / f"legacy-v{old_version}.sqlite3"
    _make_legacy_database(path, old_version)

    connection = connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION

        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {
            "projects",
            "journal_entries",
            "project_tasks",
            "project_decisions",
            "agent_sessions",
            "session_events",
            "file_events",
            "commits",
            "remote_snapshots",
            "file_activity_state",
            "visits",
            "events",
            "code_indexed_files",
            "code_symbols",
            "code_imports",
            "focus_sessions",
            "focus_commits",
            "usage_log",
        }.issubset(tables)

        for table in ("code_indexed_files", "code_symbols", "code_imports"):
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            assert "language" in columns
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

        task_columns = {row[1] for row in connection.execute("PRAGMA table_info(project_tasks)")}
        assert {"priority", "due", "origin"}.issubset(task_columns)
        decision_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(project_decisions)")
        }
        assert {"status", "superseded_by", "superseded_at"}.issubset(decision_columns)
        entry_columns = {row[1] for row in connection.execute("PRAGMA table_info(journal_entries)")}
        assert "pinned" in entry_columns

        # The FTS5 index exists; upgrades through v12 re-backfilled it from the
        # seeded note. A v12→v13 migration touches no journal data, so the
        # fixture's post-connect seed is honestly absent there.
        fts_rows = connection.execute(
            "SELECT kind, ref FROM search_fts WHERE ref = 'note-1'"
        ).fetchall()
        expected_fts = [("note", "note-1")] if old_version < 12 else []
        assert [(row["kind"], row["ref"]) for row in fts_rows] == expected_fts

        assert (
            connection.execute("SELECT name FROM projects WHERE id = 'project-1'").fetchone()[0]
            == "preserved"
        )
        assert (
            connection.execute("SELECT body FROM journal_entries WHERE id = 'note-1'").fetchone()[0]
            == "Original journal data"
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_database_refuses_a_newer_schema(tmp_path: Path) -> None:
    path = tmp_path / "future.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")

    with pytest.raises(RuntimeError, match="newer than this Breezy Trace build"):
        connect(path)


def test_connect_closes_handle_when_schema_is_newer(tmp_path: Path, monkeypatch) -> None:
    import breezy_trace.core.database as database_module

    path = tmp_path / "future-schema.sqlite3"
    with sqlite3.connect(path) as setup:
        setup.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")

    original_connect = sqlite3.connect
    opened = []

    def tracking_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(database_module.sqlite3, "connect", tracking_connect)
    with pytest.raises(RuntimeError, match="newer than this Breezy Trace build"):
        database_module.connect(path)

    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].execute("SELECT 1")
