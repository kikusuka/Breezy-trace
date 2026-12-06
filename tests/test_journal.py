"""Tests for project journal persistence."""

import json
import subprocess
from pathlib import Path

import pytest

from breezy_trace.core.events import list_events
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
    assert decision["status"] == "active"


def test_add_decision_with_supersedes_marks_old_one(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    old_id = store.add_decision(project, "Storage", "Use JSON files")
    new_id = store.add_decision(
        project, "Storage", "Use SQLite", supersedes=old_id, at="2026-02-02T00:00:00+00:00"
    )

    rows = {row["id"]: row for row in store.list_decisions(project)}
    old, new = rows[old_id], rows[new_id]
    assert old["status"] == "superseded"
    assert old["superseded_by"] == new_id
    assert old["superseded_at"] is not None
    assert new["status"] == "active"

    # Active decisions lead the list; superseded history follows.
    listed = store.list_decisions(project)
    assert [row["id"] for row in listed] == [new_id, old_id]
    assert [row["id"] for row in store.list_decisions(project, status="superseded")] == [old_id]

    # A superseded decision cannot be superseded again.
    with pytest.raises(ValueError, match="already superseded"):
        store.add_decision(project, "Third", "Use files", supersedes=old_id)
    with pytest.raises(ValueError, match="No such decision"):
        store.add_decision(project, "Third", "Use files", supersedes="missing")


def test_supersede_and_reinstate_decision(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    first = store.add_decision(project, "First", "A")
    second = store.add_decision(project, "Second", "B")

    assert store.supersede_decision(project, first, second) is True
    row = next(r for r in store.list_decisions(project, status="superseded") if r["id"] == first)
    assert row["superseded_by"] == second

    # Same-project and active-state rules are enforced.
    assert store.supersede_decision(project, first, second) is False  # already superseded
    assert store.supersede_decision(project, first, first) is False
    assert store.supersede_decision(project, "missing", second) is False

    assert store.reinstate_decision(project, first) is True
    row = next(r for r in store.list_decisions(project) if r["id"] == first)
    assert row["status"] == "active" and row["superseded_by"] is None
    assert store.reinstate_decision(project, first) is False  # already active


def test_decision_transitions_write_events(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3", source="human:tui")
    old_id = store.add_decision(project, "Old call", "Use callbacks")
    new_id = store.add_decision(project, "New call", "Use await", supersedes=old_id)

    rows = list_events(project.id, kinds=["decision"], db_path=store.db_path)
    metas = [json.loads(row["meta_json"]) for row in rows]
    assert any(meta.get("supersedes") == old_id for meta in metas)
    assert any(
        meta.get("superseded") is True and meta.get("superseded_by") == new_id for meta in metas
    )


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


def test_update_note_edits_fields_and_stamps_updated_at(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    note_id = store.add_note(project, "Old title", "old body", at="2026-01-01T00:00:00+00:00")

    assert (
        store.update_note(project, note_id, title="New title", at="2026-02-01T00:00:00+00:00")
        is True
    )
    row = next(r for r in store.list_entries(project) if r["id"] == note_id)
    assert row["title"] == "New title" and row["body"] == "old body"
    assert row["updated_at"] == "2026-02-01T00:00:00+00:00"

    # A None field leaves the other untouched; a missing note is a no-op.
    assert store.update_note(project, note_id, body="new body") is True
    row = next(r for r in store.list_entries(project) if r["id"] == note_id)
    assert row["title"] == "New title" and row["body"] == "new body"
    assert store.update_note(project, "missing", title="x") is False
    with pytest.raises(ValueError, match="title"):
        store.update_note(project, note_id, title="   ")


def test_pin_and_unpin_note_filters_list_entries(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    keep = store.add_note(project, "Keep this")
    store.add_note(project, "Just a passing thought")

    assert store.set_note_pinned(project, keep, True) is True
    assert store.set_note_pinned(project, "missing", True) is False

    pinned = store.list_entries(project, pinned=True)
    unpinned = store.list_entries(project, pinned=False)
    assert [row["id"] for row in pinned] == [keep]
    assert [row["title"] for row in unpinned] == ["Just a passing thought"]
    assert store.list_entries(project)[0]["title"] == "Just a passing thought"

    assert store.set_note_pinned(project, keep, False) is True
    assert store.list_entries(project, pinned=True) == []


def test_note_edits_and_pins_write_events(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3", source="human:tui")
    note_id = store.add_note(project, "Draft", "body")

    store.update_note(project, note_id, title="Draft v2")
    store.set_note_pinned(project, note_id, True)

    rows = list_events(project.id, kinds=["note"], db_path=store.db_path)
    metas = [json.loads(row["meta_json"]) for row in rows]
    assert any(meta.get("edited") is True for meta in metas)
    assert any(meta.get("pinned") is True for meta in metas)
