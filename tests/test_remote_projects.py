"""Remote-only projects (ADR-010): identity without a local clone."""

import json
import sys
from pathlib import Path

import pytest

from breezy_trace import cli
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectError, ProjectRegistry


def make_registry(tmp_path: Path) -> ProjectRegistry:
    return ProjectRegistry(tmp_path / "trace.sqlite3")


def test_register_remote_stores_identity_only(tmp_path: Path) -> None:
    registry = make_registry(tmp_path)

    project = registry.register_remote("https://github.com/owner/repo.git")

    assert project.is_remote
    assert project.remote_url == "https://github.com/owner/repo.git"
    assert project.path == "https://github.com/owner/repo.git"
    assert project.name == "repo"


def test_register_remote_accepts_scp_like_and_custom_name(tmp_path: Path) -> None:
    registry = make_registry(tmp_path)

    project = registry.register_remote("git@gitlab.com:group/sub/repo.git", name="Lab")

    assert project.is_remote
    assert project.name == "Lab"
    assert project.remote_url == "git@gitlab.com:group/sub/repo.git"


@pytest.mark.parametrize(
    "bad",
    [
        "not a url",
        "./local-folder",
        "/abs/path",
        "C:\\repos\\thing",
        "https://github.com/",  # no slug
    ],
)
def test_register_remote_rejects_non_remotes(tmp_path: Path, bad: str) -> None:
    registry = make_registry(tmp_path)
    with pytest.raises(ProjectError):
        registry.register_remote(bad)


def test_register_remote_rejects_duplicates(tmp_path: Path) -> None:
    registry = make_registry(tmp_path)
    registry.register_remote("https://github.com/owner/repo.git")
    with pytest.raises(ProjectError):
        registry.register_remote("https://github.com/owner/repo.git")


def test_remote_project_supports_journal_features(tmp_path: Path) -> None:
    registry = make_registry(tmp_path)
    project = registry.register_remote("https://github.com/owner/repo.git")
    store = JournalStore(registry.db_path)

    note_id = store.add_note(project, "remote note", "remember this")
    task_id = store.add_task(project, "remote task", priority="high")
    decision_id = store.add_decision(project, "remote decision", "because")

    assert store.list_entries(project)[0]["id"] == note_id
    assert store.list_tasks(project, "open")[0]["id"] == task_id
    assert store.list_decisions(project)[0]["id"] == decision_id


def test_unregister_remote_by_url(tmp_path: Path) -> None:
    registry = make_registry(tmp_path)
    registry.register_remote("https://github.com/owner/repo.git")

    assert registry.unregister("https://github.com/owner/repo.git") is True
    assert registry.list_projects() == []


def test_cli_register_url_and_projects_marker(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))

    def run(argv: list[str]) -> str:
        monkeypatch.setattr(sys, "argv", argv)
        cli.main()
        return capsys.readouterr().out

    out = run(["breezy-trace", "register", "https://github.com/owner/repo.git"])
    assert "remote-only" in out

    out = run(["breezy-trace", "projects"])
    assert "remote-only" in out
    assert "https://github.com/owner/repo.git" in out

    out = run(["breezy-trace", "projects", "--json"])
    payload = json.loads(out)
    assert payload["data"][0]["remote"] is True

    # Journal writes still work through the store; timeline resolves by name.
    registry = ProjectRegistry()
    project = registry.list_projects()[0]
    JournalStore(registry.db_path).add_note(project, "via store")

    out = run(["breezy-trace", "timeline", "--project", "repo", "--kind", "note", "--json"])
    payload = json.loads(out)
    assert any(row["title"] == "via store" for row in payload["data"])

    assert run(["breezy-trace", "unregister", "repo"]).strip() == "Unregistered repo"
