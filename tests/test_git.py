import os
import subprocess
from pathlib import Path

import pytest

from breezy_trace.services.git import inspect_status, recent_commits


def test_git_status_reports_untracked_file(tmp_path: Path) -> None:
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    (tmp_path / "hello.txt").write_text("hello", encoding="utf-8")

    status = inspect_status(tmp_path)

    assert status.untracked == 1
    assert status.clean is False
    assert "untracked" in status.summary


def test_git_status_reads_branch_before_first_commit(tmp_path: Path) -> None:
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    expected_branch = subprocess.run(
        ["git", "-C", str(tmp_path), "branch", "--show-current"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    status = inspect_status(tmp_path)

    assert status.branch == expected_branch


def test_recent_commits_returns_local_history(tmp_path: Path) -> None:
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "trace@example.test"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Trace Test"],
        check=True,
    )
    (tmp_path / "hello.txt").write_text("hello", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "hello.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "Initial project"],
        check=True,
        capture_output=True,
    )

    commits = recent_commits(tmp_path)

    assert len(commits) == 1
    assert commits[0]["subject"] == "Initial project"
    assert len(commits[0]["sha"]) == 7


def test_git_status_labels_detached_head(tmp_path: Path) -> None:
    import subprocess

    from breezy_trace.services.git import inspect_status

    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Trace Test"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "trace@example.invalid"],
        check=True,
    )
    (tmp_path / "file.txt").write_text("one", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "file.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "initial"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "checkout", "--detach"], check=True, capture_output=True
    )

    assert inspect_status(tmp_path).branch == "detached HEAD"


def test_git_status_handles_missing_git(monkeypatch, tmp_path: Path) -> None:
    import subprocess

    from breezy_trace.services.git import inspect_status

    def missing_git(*_args, **_kwargs):
        raise FileNotFoundError("git executable not found")

    monkeypatch.setattr(subprocess, "run", missing_git)
    status = inspect_status(tmp_path)
    assert status.clean is False
    assert "unavailable" in status.summary.lower() or "unavailable" in status.branch.lower()


@pytest.mark.skipif(os.name == "nt", reason="Windows filenames cannot contain newlines")
def test_git_status_counts_newline_filename_as_one_path(tmp_path: Path) -> None:
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    (tmp_path / "line\nbreak.txt").write_text("hello", encoding="utf-8")

    status = inspect_status(tmp_path)

    assert status.untracked == 1
    assert status.clean is False


def test_terminal_text_replaces_control_characters() -> None:
    from breezy_trace.services.git import _clean_terminal_text

    cleaned = _clean_terminal_text("safe\x1b[31mred\x07\nnext")
    assert "\x1b" not in cleaned
    assert "\x07" not in cleaned
    assert "safe" in cleaned and "red" in cleaned
    assert "\nnext" in cleaned


def test_git_status_parses_nul_records_without_creating_newline_filename(
    monkeypatch, tmp_path: Path
) -> None:
    from subprocess import CompletedProcess

    import breezy_trace.services.git as git_module

    monkeypatch.setattr(
        git_module,
        "_run",
        lambda *_args, **_kwargs: CompletedProcess(
            args=["git"],
            returncode=0,
            stdout="## main\0?? line\nbreak.txt\0",
            stderr="",
        ),
    )

    status = inspect_status(tmp_path)

    assert status.branch == "main"
    assert status.untracked == 1
    assert status.clean is False


def test_terminal_sanitizer_preserves_git_protocol_delimiters() -> None:
    from breezy_trace.services.git import _clean_terminal_text

    assert _clean_terminal_text("branch\0sha\x1fsubject") == "branch\0sha\x1fsubject"


def _commit_at(repo: Path, name: str, when: str) -> None:
    """Commit ``name`` with both Git dates pinned to ``when`` (ISO-8601)."""
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_DATE": when,
    }
    (repo / name).write_text(name, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", name], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", f"add {name}"],
        check=True,
        capture_output=True,
        env=env,
    )


def _repo_with_dated_commits(tmp_path: Path) -> Path:
    repo = tmp_path / "dated"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    _commit_at(repo, "old.txt", "2026-12-01T09:00:00+00:00")
    _commit_at(repo, "mid.txt", "2026-12-01T10:00:00+00:00")
    _commit_at(repo, "new.txt", "2026-12-01T11:00:00+00:00")
    return repo


def test_commits_between_returns_only_the_window(tmp_path: Path) -> None:
    from breezy_trace.services.git import commits_between

    repo = _repo_with_dated_commits(tmp_path)
    rows = commits_between(repo, "2026-12-01T09:30:00+00:00", "2026-12-01T10:30:00+00:00")
    assert [row["subject"] for row in rows] == ["add mid.txt"]
    assert len(rows[0]["sha"]) == 40
    assert rows[0]["committed_at"].startswith("2026-12-01T10:00:00")


def test_commits_between_empty_window_and_non_repo(tmp_path: Path) -> None:
    from breezy_trace.services.git import commits_between

    repo = _repo_with_dated_commits(tmp_path)
    assert commits_between(repo, "2026-12-02T00:00:00+00:00", "2026-12-03T00:00:00+00:00") == []
    assert (
        commits_between(
            tmp_path / "missing", "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00"
        )
        == []
    )


def test_commits_between_validates_limit(tmp_path: Path) -> None:
    from breezy_trace.services.git import commits_between

    with pytest.raises(ValueError, match="between 1 and 500"):
        commits_between(tmp_path, "a", "b", limit=0)


def test_git_status_retries_once_after_a_timeout(monkeypatch, tmp_path: Path) -> None:
    """A single slow spawn must not read as 'Git is unavailable'."""
    import subprocess as subprocess_module
    from subprocess import CompletedProcess

    import breezy_trace.services.git as git_module

    calls = []

    def flaky(*_args, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise subprocess_module.TimeoutExpired(cmd=["git"], timeout=5)
        return CompletedProcess(args=["git"], returncode=0, stdout="## main\0", stderr="")

    monkeypatch.setattr(git_module.subprocess, "run", flaky)
    status = git_module.inspect_status(tmp_path)
    assert status.branch == "main"
    assert len(calls) == 2


def test_git_status_still_unavailable_after_two_timeouts(monkeypatch, tmp_path: Path) -> None:
    import subprocess as subprocess_module

    import breezy_trace.services.git as git_module

    calls = []

    def always_slow(*_args, **_kwargs):
        calls.append(1)
        raise subprocess_module.TimeoutExpired(cmd=["git"], timeout=5)

    monkeypatch.setattr(git_module.subprocess, "run", always_slow)
    status = git_module.inspect_status(tmp_path)
    assert status.branch == "unknown"
    assert len(calls) == 2
