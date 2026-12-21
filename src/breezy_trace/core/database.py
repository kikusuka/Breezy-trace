"""SQLite storage and schema migrations for Breezy Trace."""

import sqlite3
from pathlib import Path

from breezy_trace.core.time import utc_now

SCHEMA_VERSION = 16

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    registered_at TEXT NOT NULL,
    last_opened_at TEXT
);

CREATE TABLE IF NOT EXISTS journal_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    entry_type TEXT NOT NULL DEFAULT 'note',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS project_decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    context TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    external_id TEXT,
    started_at TEXT,
    ended_at TEXT,
    source TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS session_events (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS file_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE SET NULL,
    path TEXT NOT NULL,
    event_type TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    evidence TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS commits (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    sha TEXT NOT NULL,
    branch TEXT,
    committed_at TEXT,
    subject TEXT NOT NULL,
    PRIMARY KEY (project_id, sha)
);

CREATE TABLE IF NOT EXISTS remote_snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    remote_name TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_journal_project_created
    ON journal_entries(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_project_status
    ON project_tasks(project_id, status);
CREATE INDEX IF NOT EXISTS idx_sessions_project_started
    ON agent_sessions(project_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_file_events_project_observed
    ON file_events(project_id, observed_at DESC);
"""

# Populates the FTS5 index from the editable journal tables. ``JournalStore``
# keeps it in step on every write; this runs once per database at migration
# time and again on demand via ``JournalStore.rebuild_search_index``.
SEARCH_FTS_BACKFILL = """
INSERT INTO search_fts (kind, ref, project_id, title, body, status, created_at)
SELECT 'note', id, project_id, title, body, '', created_at
FROM journal_entries;

INSERT INTO search_fts (kind, ref, project_id, title, body, status, created_at)
SELECT 'task', id, project_id, title, details, status, created_at
FROM project_tasks;

INSERT INTO search_fts (kind, ref, project_id, title, body, status, created_at)
SELECT 'decision', id, project_id, title,
       decision || CASE WHEN context <> '' THEN ' - ' || context ELSE '' END,
       status, created_at
FROM project_decisions;
"""


def connect(path: Path) -> sqlite3.Connection:
    """Open a configured SQLite connection and ensure the schema exists.

    The returned connection is owned by the caller and must be explicitly
    closed. A sqlite connection context manager manages transactions only.
    """
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema version {version} is newer than this Breezy Trace build "
                f"supports ({SCHEMA_VERSION})."
            )
        if 1 <= version < SCHEMA_VERSION:
            _backup_before_migration(path, version)
        if version < 1:
            with connection:
                connection.executescript(_SCHEMA)
                connection.execute("PRAGMA user_version = 1")
            version = 1
        if version < 2:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS file_activity_state (
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        path TEXT NOT NULL,
                        status_code TEXT NOT NULL,
                        last_seen_at TEXT NOT NULL,
                        PRIMARY KEY (project_id, path)
                    );
                    CREATE INDEX IF NOT EXISTS idx_file_activity_state_project
                        ON file_activity_state(project_id);
                    """
                )
                connection.execute("PRAGMA user_version = 2")
            version = 2
        if version < 3:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS code_indexed_files (
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        path TEXT NOT NULL, content_hash TEXT NOT NULL, indexed_at TEXT NOT NULL,
                        parse_error TEXT, PRIMARY KEY (project_id, path)
                    );
                    CREATE TABLE IF NOT EXISTS code_symbols (
                        id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        path TEXT NOT NULL, name TEXT NOT NULL, qualified_name TEXT NOT NULL,
                        kind TEXT NOT NULL, line INTEGER NOT NULL, end_line INTEGER NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS code_imports (
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        path TEXT NOT NULL, module TEXT NOT NULL, line INTEGER NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_code_symbols_project_name
                        ON code_symbols(project_id, name);
                    CREATE INDEX IF NOT EXISTS idx_code_symbols_project_path
                        ON code_symbols(project_id, path, line);
                    CREATE INDEX IF NOT EXISTS idx_code_imports_project_module
                        ON code_imports(project_id, module);
                    """
                )
                connection.execute("PRAGMA user_version = 3")
            version = 3
        if version < 4:
            with connection:
                connection.executescript(
                    """
                    ALTER TABLE code_indexed_files ADD COLUMN language TEXT NOT NULL DEFAULT 'python';
                    ALTER TABLE code_symbols ADD COLUMN language TEXT NOT NULL DEFAULT 'python';
                    ALTER TABLE code_imports ADD COLUMN language TEXT NOT NULL DEFAULT 'python';
                    CREATE INDEX IF NOT EXISTS idx_code_symbols_project_language
                        ON code_symbols(project_id, language);
                    CREATE INDEX IF NOT EXISTS idx_code_imports_project_language
                        ON code_imports(project_id, language);
                    """
                )
                connection.execute("PRAGMA user_version = 4")
            version = 4
        if version < 5:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS visits (
                        id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        opened_at_utc TEXT NOT NULL,
                        closed_at_utc TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_visits_project_opened
                        ON visits(project_id, opened_at_utc DESC);
                    """
                )
                connection.execute("PRAGMA user_version = 5")
            version = 5
        if version < 6:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        ts_utc TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        source TEXT NOT NULL,
                        ref TEXT,
                        title TEXT NOT NULL,
                        body TEXT NOT NULL DEFAULT '',
                        meta_json TEXT NOT NULL DEFAULT '{}',
                        deleted_at TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_events_project_ts
                        ON events(project_id, ts_utc DESC);
                    CREATE INDEX IF NOT EXISTS idx_events_project_kind
                        ON events(project_id, kind);
                    """
                )
                # Backfill the timeline from the editable tables (ADR-002).
                # The original writer is unknowable, so backfilled rows are
                # marked source='system' with meta_json.backfilled=true.
                connection.executescript(
                    """
                    INSERT INTO events
                        (id, project_id, ts_utc, kind, source, ref, title, body, meta_json)
                    SELECT 'backfill-' || entry_type || '-' || id,
                           project_id, created_at, entry_type, 'system', id,
                           title, body, '{"backfilled":true}'
                    FROM journal_entries;

                    INSERT INTO events
                        (id, project_id, ts_utc, kind, source, ref, title, body, meta_json)
                    SELECT 'backfill-task-' || id || '-created',
                           project_id, created_at, 'task', 'system', id,
                           title, details,
                           json_object('backfilled', true, 'status', status)
                    FROM project_tasks;

                    INSERT INTO events
                        (id, project_id, ts_utc, kind, source, ref, title, body, meta_json)
                    SELECT 'backfill-task-' || id || '-completed',
                           project_id, completed_at, 'task', 'system', id,
                           title, details,
                           '{"backfilled":true,"completed":true}'
                    FROM project_tasks
                    WHERE status = 'done' AND completed_at IS NOT NULL;

                    INSERT INTO events
                        (id, project_id, ts_utc, kind, source, ref, title, body, meta_json)
                    SELECT 'backfill-decision-' || id,
                           project_id, created_at, 'decision', 'system', id,
                           title, decision,
                           json_object('backfilled', true, 'context', context)
                    FROM project_decisions;

                    INSERT INTO events
                        (id, project_id, ts_utc, kind, source, ref, title, body, meta_json)
                    SELECT 'backfill-visit-' || id || '-open',
                           project_id, opened_at_utc, 'visit', 'system', id,
                           'Opened project', '', '{"backfilled":true}'
                    FROM visits;

                    INSERT INTO events
                        (id, project_id, ts_utc, kind, source, ref, title, body, meta_json)
                    SELECT 'backfill-visit-' || id || '-close',
                           project_id, closed_at_utc, 'visit', 'system', id,
                           'Closed visit', '', '{"backfilled":true}'
                    FROM visits
                    WHERE closed_at_utc IS NOT NULL;
                    """
                )
                connection.execute("PRAGMA user_version = 6")
            version = 6
        if version < 7:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS focus_sessions (
                        id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        task_id TEXT REFERENCES project_tasks(id) ON DELETE SET NULL,
                        intent TEXT NOT NULL DEFAULT '',
                        started_at_utc TEXT NOT NULL,
                        ended_at_utc TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_focus_sessions_project
                        ON focus_sessions(project_id, started_at_utc DESC);
                    CREATE INDEX IF NOT EXISTS idx_focus_sessions_open
                        ON focus_sessions(ended_at_utc) WHERE ended_at_utc IS NULL;
                    """
                )
                connection.execute("PRAGMA user_version = 7")
            version = 7
        if version < 8:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS focus_commits (
                        session_id TEXT NOT NULL REFERENCES focus_sessions(id) ON DELETE CASCADE,
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        sha TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        committed_at TEXT,
                        PRIMARY KEY (session_id, sha)
                    );
                    CREATE INDEX IF NOT EXISTS idx_focus_commits_project
                        ON focus_commits(project_id, committed_at DESC);
                    """
                )
                connection.execute("PRAGMA user_version = 8")
            version = 8
        if version < 9:
            with connection:
                connection.executescript(
                    """
                    ALTER TABLE project_tasks
                        ADD COLUMN priority TEXT NOT NULL DEFAULT 'normal';
                    ALTER TABLE project_tasks ADD COLUMN due TEXT;
                    ALTER TABLE project_tasks
                        ADD COLUMN origin TEXT NOT NULL DEFAULT 'manual';
                    """
                )
                connection.execute("PRAGMA user_version = 9")
            version = 9
        if version < 10:
            with connection:
                connection.executescript(
                    """
                    ALTER TABLE project_decisions
                        ADD COLUMN status TEXT NOT NULL DEFAULT 'active';
                    ALTER TABLE project_decisions ADD COLUMN superseded_by TEXT
                        REFERENCES project_decisions(id) ON DELETE SET NULL;
                    ALTER TABLE project_decisions ADD COLUMN superseded_at TEXT;
                    """
                )
                connection.execute("PRAGMA user_version = 10")
            version = 10
        if version < 11:
            with connection:
                connection.execute(
                    "ALTER TABLE journal_entries ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"
                )
                connection.execute("PRAGMA user_version = 11")
            version = 11
        if version < 12:
            with connection:
                try:
                    connection.execute(
                        """CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
                            kind UNINDEXED, ref UNINDEXED, project_id UNINDEXED,
                            title, body, status UNINDEXED, created_at UNINDEXED
                        )"""
                    )
                except sqlite3.OperationalError:
                    # Builds without the FTS5 module keep LIKE-based search.
                    pass
                else:
                    connection.executescript(SEARCH_FTS_BACKFILL)
                connection.execute("PRAGMA user_version = 12")
            version = 12
        if version < 13:
            with connection:
                connection.executescript(
                    """
                    ALTER TABLE code_indexed_files ADD COLUMN mtime_ns INTEGER;
                    ALTER TABLE code_indexed_files ADD COLUMN size_bytes INTEGER;
                    """
                )
                connection.execute("PRAGMA user_version = 13")
            version = 13
        if version < 14:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS test_runs (
                        id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        command TEXT NOT NULL,
                        exit_code INTEGER NOT NULL,
                        passed INTEGER,
                        failed INTEGER,
                        skipped INTEGER,
                        errors INTEGER,
                        duration_seconds REAL,
                        finished_at TEXT NOT NULL,
                        source TEXT NOT NULL DEFAULT 'human:cli'
                    );
                    CREATE INDEX IF NOT EXISTS idx_test_runs_project
                        ON test_runs(project_id, finished_at);
                    """
                )
                connection.execute("PRAGMA user_version = 14")
            version = 14
        if version < 15:
            with connection:
                connection.execute("ALTER TABLE projects ADD COLUMN remote_url TEXT")
                connection.execute("PRAGMA user_version = 15")
            version = 15
        if version < 16:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS usage_log (
                        id TEXT PRIMARY KEY,
                        ts_utc TEXT NOT NULL,
                        project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
                        session_id TEXT NOT NULL,
                        source TEXT NOT NULL,
                        channel TEXT NOT NULL,
                        tool_or_command TEXT NOT NULL,
                        returned_tokens INTEGER NOT NULL,
                        baseline_tokens INTEGER NOT NULL,
                        baseline_method TEXT NOT NULL,
                        files_count INTEGER NOT NULL,
                        detail TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_usage_log_ts ON usage_log(ts_utc);
                    """
                )
                connection.execute("PRAGMA user_version = 16")
            version = 16
        return connection
    except BaseException:
        connection.close()
        raise


def _backup_before_migration(path: Path, version: int) -> None:
    """Snapshot the database before the first pending schema migration (ADR-002).

    The backup uses the same validated SQLite backup path as manual backups
    and lands beside the database as
    ``<name>.backup-v<old>-to-v<new>-<UTC stamp><suffix>``.
    """
    from breezy_trace.core.backup import backup_database

    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(
        f"{path.stem}.backup-v{version}-to-v{SCHEMA_VERSION}-{stamp}{path.suffix}"
    )
    backup_database(path, target)
