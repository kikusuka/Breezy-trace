"""Opt-in Git hooks (ADR-007): install/status/uninstall and hook recording."""

import os
import subprocess
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.core.events import list_events
from breezy_trace.services.git import head_commit, hooks_dir
from breezy_trace.services.hooks import (
    MANAGED_HOOKS,
    hook_script,
    hook_status,
    install_hooks,
    uninstall_hooks,
)
from breezy_trace.services.registry import ProjectRegistry


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    return path


def _commit(repo: Path, message: str = "work") -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    (repo / "file.txt").write_text(message, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "file.txt"], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", message],
        check=True,
        capture_output=True,
        env=env,
    )


def test_install_hooks_writes_managed_scripts(tmp_path: Path) -> None:
    hooks = tmp_path / ".git" / "hooks"
    results = install_hooks(hooks, python="/usr/bin/python3")

    assert results == dict.fromkeys(MANAGED_HOOKS, "installed")
    for name in MANAGED_HOOKS:
        text = (hooks / name).read_text(encoding="utf-8")
        assert "#!/bin/sh" in text
        assert '"/usr/bin/python3" -m breezy_trace hook ' + name in text
        assert "exit 0" in text
        assert hook_status(hooks, name) == "ours"


def test_install_hooks_is_idempotent_and_never_touches_foreign(tmp_path: Path) -> None:
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    foreign = hooks / "post-commit"
    foreign.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")

    first = install_hooks(hooks)
    assert first["post-commit"] == "foreign"
    assert first["post-merge"] == "installed"
    assert foreign.read_text(encoding="utf-8") == "#!/bin/sh\necho mine\n"

    second = install_hooks(hooks)
    assert second["post-commit"] == "foreign"
    assert second["post-merge"] == "already"


def test_uninstall_removes_only_our_hooks(tmp_path: Path) -> None:
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    foreign = hooks / "post-commit"
    foreign.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
    install_hooks(hooks)

    removed = uninstall_hooks(hooks)
    assert removed == ["post-merge"]
    assert foreign.exists()
    assert hook_status(hooks, "post-merge") == "missing"


def test_hook_status_reports_missing_foreign_and_ours(tmp_path: Path) -> None:
    hooks = tmp_path / "hooks"
    assert hook_status(hooks, "post-commit") == "missing"

    hooks.mkdir()
    (hooks / "post-commit").write_text("foreign", encoding="utf-8")
    assert hook_status(hooks, "post-commit") == "foreign"

    install_hooks(hooks)
    assert hook_status(hooks, "post-merge") == "ours"


def test_hook_script_always_exits_zero_and_swallows_errors() -> None:
    script = hook_script("python", "post-commit")
    assert ">/dev/null 2>&1 || true" in script
    assert script.rstrip().endswith("exit 0")


def test_hooks_dir_resolves_git_path(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    resolved = hooks_dir(repo)
    assert resolved is not None
    assert resolved.name == "hooks"
    assert (resolved.parent / "HEAD").exists() or "hooks" in str(resolved)

    # Outside any repository there is nowhere safe to write.
    assert hooks_dir(tmp_path / "not-a-repo") is None or not (tmp_path / "not-a-repo").exists()


def test_head_commit_reports_sha_subject_and_branch(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    # Unborn HEAD: nothing to record yet.
    assert head_commit(repo) is None

    _commit(repo, "first real commit")
    head = head_commit(repo)
    assert head is not None
    assert len(head["sha"]) == 40
    assert head["subject"] == "first real commit"
    assert head["branch"]


def _isolate_data(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))


def _run_hook(monkeypatch, name: str, cwd: Path) -> None:
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "hook", name])
    monkeypatch.chdir(cwd)
    cli.main()


def test_hook_records_commit_event_for_registered_project(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    _commit(repo, "ship the feature")

    _run_hook(monkeypatch, "post-commit", repo)

    events = list_events(project.id, db_path=ProjectRegistry().db_path)
    (event,) = [row for row in events if row["kind"] == "commit"]
    assert event["source"] == "git"
    assert event["title"] == "ship the feature"
    assert event["ref"]
    assert "post-commit" in event["meta_json"]


def test_hook_records_merge_event(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    _commit(repo)

    _run_hook(monkeypatch, "post-merge", repo)

    events = list_events(project.id, db_path=ProjectRegistry().db_path)
    (event,) = [row for row in events if row["kind"] == "merge"]
    assert event["source"] == "git"
    assert "post-merge" in event["meta_json"]


def test_hook_is_silent_outside_registered_projects(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    _commit(repo)

    # Unregistered repo and unborn HEAD must both be quiet no-ops.
    _run_hook(monkeypatch, "post-commit", repo)
    registered = ProjectRegistry().register(repo)
    empty = _repo(tmp_path / "empty")
    ProjectRegistry().register(empty)
    _run_hook(monkeypatch, "post-commit", empty)

    db = ProjectRegistry().db_path
    assert [row for row in list_events(registered.id, db_path=db) if row["kind"] == "commit"] == []
    assert list_events("", db_path=db, kinds=["commit"]) == []


def test_hooks_install_status_uninstall_cli_roundtrip(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    def run(*argv: str) -> str:
        monkeypatch.setattr(sys, "argv", ["breezy-trace", *argv])
        monkeypatch.chdir(repo)
        cli.main()
        return capsys.readouterr().out

    out = run("hooks", "install")
    assert "Installed hooks" in out
    hooks = hooks_dir(repo)
    assert hooks is not None
    assert all(hook_status(hooks, name) == "ours" for name in MANAGED_HOOKS)

    out = run("hooks", "status")
    assert "post-commit: installed" in out
    assert "post-merge: installed" in out

    out = run("hooks", "install")
    assert "already installed" in out

    out = run("hooks", "uninstall")
    assert "Removed hooks" in out
    assert all(hook_status(hooks, name) == "missing" for name in MANAGED_HOOKS)
