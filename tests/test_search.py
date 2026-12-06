"""Tests for FTS5-backed cross-project search."""

import sqlite3
import subprocess
from pathlib import Path

import pytest

from breezy_trace.services.journal import JournalStore, parse_search_filter
from breezy_trace.services.registry import ProjectRegistry


def registered_project(tmp_path: Path, name: str = "proj"):
    repo = tmp_path / name
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    return ProjectRegistry(tmp_path / "trace.sqlite3").register(repo)


def test_fts_prefix_and_relevance_ordering(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    body_only = store.add_note(project, "Weekly notes", "remember the picker redesign")
    title_hit = store.add_note(project, "Picker redesign", "wide layout notes")

    rows = store.search_all("pick")
    assert [row["ref"] for row in rows] == [title_hit, body_only]
    # New row shape carries ref and a match-context snippet.
    assert rows[1]["snippet"]


def test_search_filters_by_kind_and_project(tmp_path: Path) -> None:
    project = registered_project(tmp_path, "alpha")
    store = JournalStore(tmp_path / "trace.sqlite3")
    store.add_note(project, "sqlite notes", "body")
    task_id = store.add_task(project, "sqlite migration", "details")
    store.complete_task(project, task_id)

    # kind filter
    rows = store.search_all("sqlite", kinds=["task"])
    assert [row["kind"] for row in rows] == ["task"]
    assert [row["status"] for row in rows] == ["done"]

    # project filter by name and by id
    by_name = store.search_all("sqlite", project="ALPHA")
    assert {row["project_name"] for row in by_name} == {"alpha"}
    by_id = store.search_all("sqlite", project=project.id)
    assert len(by_id) == len(by_name) == 2
    assert store.search_all("sqlite", project="nonexistent") == []

    with pytest.raises(ValueError, match="kind"):
        store.search_all("sqlite", kinds=["bogus"])


def test_edits_and_status_changes_resync_the_index(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    note_id = store.add_note(project, "draft", "nothing searchable yet")
    task_id = store.add_task(project, "chore", "zebra details")
    decision_id = store.add_decision(project, "Storage", "Use JSON files")

    # Only the task matches "zebra" until the note is edited into it.
    assert [r["kind"] for r in store.search_all("zebra")] == ["task"]
    store.update_note(project, note_id, title="zebra crossing")
    assert {r["kind"] for r in store.search_all("zebra")} == {"note", "task"}

    # Completing a task keeps it searchable but flips its indexed status.
    store.complete_task(project, task_id)
    rows = {r["ref"]: r for r in store.search_all("zebra", kinds=["task"])}
    assert rows[task_id]["status"] == "done"
    store.reopen_task(project, task_id)
    rows = {r["ref"]: r for r in store.search_all("zebra", kinds=["task"])}
    assert rows[task_id]["status"] == "open"

    # Superseding a decision keeps both sides honest in the index.
    store.add_decision(project, "Storage v2", "Use SQLite", supersedes=decision_id)
    rows = {r["ref"]: r for r in store.search_all("json", kinds=["decision"])}
    assert rows[decision_id]["status"] == "superseded"
    store.reinstate_decision(project, decision_id)
    rows = {r["ref"]: r for r in store.search_all("json", kinds=["decision"])}
    assert rows[decision_id]["status"] == "active"


def test_punctuation_queries_fall_back_to_like(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    store.add_note(project, "100% done", "literal percent")

    # "%" has no word tokens, so it takes the LIKE path and matches literally.
    rows = store.search_all("%")
    assert [row["title"] for row in rows] == ["100% done"]
    assert store.search_all("") == []
    assert store.search_all("   ") == []


def test_rebuild_search_index_repairs_drift(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    note_id = store.add_note(project, "uniquephrase here", "body")
    assert store.search_all("uniquephrase")

    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DELETE FROM search_fts")
    assert store.search_all("uniquephrase") == []

    assert store.rebuild_search_index() >= 1
    assert [r["ref"] for r in store.search_all("uniquephrase")] == [note_id]


def test_unregistered_project_rows_are_excluded(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    store = JournalStore(tmp_path / "trace.sqlite3")
    store.add_note(project, "orphanme", "body")
    assert store.search_all("orphanme")

    registry = ProjectRegistry(tmp_path / "trace.sqlite3")
    registry.unregister(str(tmp_path / "proj"))
    # The FTS row may linger but the JOIN to projects hides it.
    assert store.search_all("orphanme") == []


def test_parse_search_filter() -> None:
    assert parse_search_filter("kind:task project:demo") == (["task"], "demo")
    assert parse_search_filter("kind:note kind:task") == (["note", "task"], None)
    assert parse_search_filter("kind:bogus project:") == (None, None)
    assert parse_search_filter("") == (None, None)
