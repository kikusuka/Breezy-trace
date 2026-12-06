"""Tests for project journal persistence."""

import subprocess
from pathlib import Path

import pytest

from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry


def registered_project(tmp_path: Path):
    repo = tmp_path / "project"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    return ProjectRegistry(tmp_path / "trace.sqlite3").register(repo)


def test_notes_are_saved_and_scoped_to_project(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")

    store.add_note(project, "Release plan", "Finish tests before tagging.")
    entries = store.list_entries(project)

    assert len(entries) == 1
    assert entries[0]["title"] == "Release plan"
    assert entries[0]["body"] == "Finish tests before tagging."


def test_tasks_can_be_completed(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    task_id = store.add_task(project, "Write documentation")

    assert store.list_tasks(project, "open")[0]["id"] == task_id
    assert store.complete_task(project, task_id) is True
    assert store.complete_task(project, task_id) is False
    assert store.list_tasks(project, "done")[0]["status"] == "done"


def test_decisions_preserve_context(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    store.add_decision(project, "Storage", "Use SQLite", "Keep core local-first.")

    decision = store.list_decisions(project)[0]
    assert decision["decision"] == "Use SQLite"
    assert decision["context"] == "Keep core local-first."


def test_empty_titles_are_rejected(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")

    with pytest.raises(ValueError, match="title"):
        store.add_note(project, "   ")


def test_task_priority_and_due_are_validated_and_stored(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")

    task_id = store.add_task(project, "Ship it", priority="HIGH", due="2026-03-01", origin="todo")
    row = next(r for r in store.list_tasks(project) if r["id"] == task_id)
    assert (row["priority"], row["due"], row["origin"]) == ("high", "2026-03-01", "todo")

    with pytest.raises(ValueError, match="priority"):
        store.add_task(project, "Bad", priority="urgent")
    with pytest.raises(ValueError, match="due date"):
        store.add_task(project, "Bad", due="next friday")


def test_open_tasks_sort_by_priority_then_age(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    store.add_task(project, "old low", priority="low", at="2026-01-01T00:00:00+00:00")
    store.add_task(project, "new high", priority="high", at="2026-02-01T00:00:00+00:00")
    store.add_task(project, "old normal", at="2026-01-15T00:00:00+00:00")

    titles = [row["title"] for row in store.list_tasks(project, "open")]
    assert titles == ["new high", "old normal", "old low"]


def test_done_tasks_sort_by_completion_newest_first(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    first = store.add_task(project, "first", at="2026-01-01T00:00:00+00:00")
    second = store.add_task(project, "second", at="2026-01-02T00:00:00+00:00")
    store.complete_task(project, first, at="2026-02-01T00:00:00+00:00")
    store.complete_task(project, second, at="2026-02-02T00:00:00+00:00")

    titles = [row["title"] for row in store.list_tasks(project, "done")]
    assert titles == ["second", "first"]


def test_reopen_task_restores_open_status(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    task_id = store.add_task(project, "Revive me")
    store.complete_task(project, task_id)

    assert store.reopen_task(project, task_id) is True
    row = store.list_tasks(project, "open")[0]
    assert row["id"] == task_id and row["completed_at"] is None
    # Reopening an open task is a no-op.
    assert store.reopen_task(project, task_id) is False
    assert store.reopen_task(project, "missing") is False
