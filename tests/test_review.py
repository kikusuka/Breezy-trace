"""Weekly review service (M20): retrospective collection and formatting."""

import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from breezy_trace.core.models import Project
from breezy_trace.services.focus import end_focus, start_focus
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.services.review import collect_review, format_review

NOW = datetime(2026, 2, 10, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "review@example.test"],
        check=True,
    )
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Review Test"], check=True)
    return path


def _commit(repo: Path, message: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Review Test",
        "GIT_AUTHOR_EMAIL": "review@example.test",
        "GIT_COMMITTER_NAME": "Review Test",
        "GIT_COMMITTER_EMAIL": "review@example.test",
        "GIT_AUTHOR_DATE": "2026-02-10T09:00:00+00:00",
        "GIT_COMMITTER_DATE": "2026-02-10T09:00:00+00:00",
    }
    (repo / "f.txt").write_text(message, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "f.txt"], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", message],
        check=True,
        capture_output=True,
        env=env,
    )


def _project(tmp_path: Path) -> tuple[Project, JournalStore, Path]:
    db = tmp_path / "data"
    db.mkdir(exist_ok=True)
    registry = ProjectRegistry(db_path=db / "trace.sqlite3")
    repo = _repo(tmp_path / "repo")
    project = registry.register(repo)
    return project, JournalStore(registry.db_path), repo


def test_collect_review_gathers_every_section(tmp_path: Path) -> None:
    project, store, repo = _project(tmp_path)
    _commit(repo, "ship the thing")

    store.add_note(project, "Retro note", body="remember this")
    task_id = store.add_task(project, "Old task")
    store.complete_task(project, task_id)
    old = store.add_decision(project, "Old call", "use sqlite")
    new = store.add_decision(project, "New call", "use postgres")
    store.supersede_decision(project, old, new)

    session_id = start_focus(
        project.id, intent="deep work", db_path=store.db_path, at=NOW - timedelta(hours=3)
    )
    end_focus(session_id, db_path=store.db_path, at=NOW - timedelta(hours=2))

    report = collect_review(store.db_path, [project], NOW - DAY, now=NOW)
    (entry,) = report

    assert entry.name == project.name
    assert [subject for _sha, _day, subject in entry.commits] == ["ship the thing"]
    (session,) = entry.focus
    assert session.intent == "deep work"
    assert session.minutes == 60
    assert session.ended_at is not None

    titles = [title for title, _decision in entry.decisions]
    assert "Old call" in titles and "New call" in titles
    assert entry.superseded == ["Old call"]
    assert entry.done == ["Old task"]
    assert entry.notes == ["Retro note"]


def test_collect_review_excludes_activity_outside_the_window(tmp_path: Path) -> None:
    project, store, _repo_path = _project(tmp_path)

    # A session from ten days ago must not appear in a 7-day review.
    session_id = start_focus(
        project.id, intent="ancient", db_path=store.db_path, at=NOW - timedelta(days=10)
    )
    end_focus(session_id, db_path=store.db_path, at=NOW - timedelta(days=10) + timedelta(hours=1))

    report = collect_review(store.db_path, [project], NOW - timedelta(days=7), now=NOW)
    assert report == [] or all(not entry.focus for entry in report)

    wider = collect_review(store.db_path, [project], NOW - timedelta(days=14), now=NOW)
    assert any(entry.focus for entry in wider)


def test_carry_over_uses_next_up_engine_with_reasons(tmp_path: Path) -> None:
    project, store, _repo_path = _project(tmp_path)
    store.add_task(project, "Ship the fix", priority="high")
    report = collect_review(store.db_path, [project], NOW - DAY, now=NOW)
    (entry,) = report
    assert entry.carry_over
    title, why = entry.carry_over[0]
    assert title == "Ship the fix"
    assert "high priority" in why


def test_format_review_markdown_sections(tmp_path: Path) -> None:
    project, store, repo = _project(tmp_path)
    _commit(repo, "ship the thing")
    store.add_decision(project, "Use sqlite", "local first")
    old = store.add_decision(project, "Use REST", "simpler")
    new = store.add_decision(project, "Use sqlite", "transactions")
    store.supersede_decision(project, old, new)
    store.add_task(project, "Write docs")

    report = collect_review(store.db_path, [project], NOW - DAY, now=NOW)
    text = format_review(report, 7)

    assert text.startswith("# Weekly review: last 7 days")
    assert "## " + project.name in text
    assert "**Shipped**" in text and "ship the thing" in text
    assert "**Decisions**" in text
    assert "Use sqlite: local first" in text
    assert "Use REST (superseded)" in text
    assert "**Still open**" in text and "Write docs" in text
    assert "open task" in text or "added" in text


def test_format_review_empty_window(tmp_path: Path) -> None:
    project, store, _repo_path = _project(tmp_path)
    report = collect_review(store.db_path, [project], NOW + DAY, now=NOW + DAY)
    text = format_review(report, 7)
    assert "Nothing recorded in this window." in text
