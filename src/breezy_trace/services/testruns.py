"""Test-run memory: recorded suite outcomes per project.

A run is recorded once, at finish, together with a ``test`` timeline event so
the journal stays the honest history. Counts come from the runner's parser;
``None`` means "the runner did not report that number" and is stored as NULL,
never guessed.
"""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from breezy_trace.core.database import connect
from breezy_trace.core.events import record_event
from breezy_trace.core.models import Project


class TestRunStore:
    __test__ = False  # not a pytest test class

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def record(
        self,
        project: Project,
        *,
        command: str,
        exit_code: int,
        passed: int | None = None,
        failed: int | None = None,
        skipped: int | None = None,
        errors: int | None = None,
        duration_seconds: float | None = None,
        source: str = "human:cli",
        at: datetime | None = None,
    ) -> str:
        command = command.strip()
        source = source.strip()
        if not command:
            raise ValueError("A test run needs the command that produced it.")
        stamp = (at or datetime.now(UTC)).isoformat()
        run_id = f"run-{uuid4().hex[:12]}"
        title = _run_title(command, exit_code, passed, failed, skipped, errors)
        with closing(connect(self.db_path)) as connection, connection:
            connection.execute(
                """
                INSERT INTO test_runs
                (id, project_id, command, exit_code, passed, failed, skipped,
                 errors, duration_seconds, finished_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    project.id,
                    command,
                    exit_code,
                    passed,
                    failed,
                    skipped,
                    errors,
                    duration_seconds,
                    stamp,
                    source,
                ),
            )
            record_event(
                project.id,
                "test",
                source,
                title,
                ref=run_id,
                meta={
                    "command": command,
                    "exit_code": exit_code,
                    "passed": passed,
                    "failed": failed,
                    "skipped": skipped,
                    "errors": errors,
                    "duration_seconds": duration_seconds,
                },
                ts=stamp,
                connection=connection,
            )
        return run_id

    def latest(self, project: Project) -> dict[str, Any] | None:
        with closing(connect(self.db_path)) as connection:
            row = connection.execute(
                """
                SELECT * FROM test_runs WHERE project_id = ?
                ORDER BY finished_at DESC, rowid DESC LIMIT 1
                """,
                (project.id,),
            ).fetchone()
        return dict(row) if row else None

    def recent(self, project: Project, limit: int = 20) -> list[dict[str, Any]]:
        if not 1 <= limit <= 200:
            raise ValueError("History limit must be between 1 and 200.")
        with closing(connect(self.db_path)) as connection:
            rows = connection.execute(
                """
                SELECT * FROM test_runs WHERE project_id = ?
                ORDER BY finished_at DESC, rowid DESC LIMIT ?
                """,
                (project.id, limit),
            ).fetchall()
        return [dict(row) for row in rows]


def _run_title(
    command: str,
    exit_code: int,
    passed: int | None,
    failed: int | None,
    skipped: int | None,
    errors: int | None,
) -> str:
    counts = []
    if passed is not None:
        counts.append(f"{passed} passed")
    if failed is not None:
        counts.append(f"{failed} failed")
    if errors is not None:
        counts.append(f"{errors} errors")
    if skipped is not None:
        counts.append(f"{skipped} skipped")
    outcome = ", ".join(counts) if counts else "no counts reported"
    status = "passed" if exit_code == 0 else "failed"
    return f"{command}: {status} ({outcome})"


def summarize(run: dict[str, Any] | None) -> str:
    """One-line human summary of a run row, or ``""`` when there is none."""
    if not run:
        return ""
    parts = []
    for key, label in (
        ("passed", "passed"),
        ("failed", "failed"),
        ("errors", "errors"),
        ("skipped", "skipped"),
    ):
        if run.get(key) is not None:
            parts.append(f"{run[key]} {label}")
    counts = ", ".join(parts) if parts else "no counts"
    duration = run.get("duration_seconds")
    when = ""
    finished = run.get("finished_at")
    if finished:
        when = f" · {finished}"
    dur = f" · {duration:.0f}s" if isinstance(duration, (int, float)) else ""
    return f"{run['command']}: {counts} · exit {run['exit_code']}{dur}{when}"
