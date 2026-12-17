import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from breezy_trace import cli
from breezy_trace.cli.output import cell, emit_kv, emit_rows, jsonable
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    return path


def _isolate_data(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))


def _run(monkeypatch, argv: list[str], cwd: Path | None = None) -> str:
    monkeypatch.setattr(sys, "argv", argv)
    if cwd is not None:
        monkeypatch.chdir(cwd)
    cli.main()
    return ""


def test_json_envelope_is_versioned_and_names_the_command(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(monkeypatch, ["breezy-trace", "projects", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert payload["version"] == 1
    assert payload["command"] == "projects"
    assert payload["data"] == [
        {
            "name": repo.name,
            "path": str(repo.resolve()),
            "remote": False,
            "warning": None,
        }
    ]


def test_plain_projects_prints_tab_separated_rows(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(monkeypatch, ["breezy-trace", "projects", "--plain"])

    lines = capsys.readouterr().out.splitlines()
    assert lines == [f"{repo.name}\t{repo.resolve()}"]


def test_tasks_json_and_plain_share_the_same_records(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    store = JournalStore(ProjectRegistry().db_path)
    task_id = store.add_task(project, "Ship it", "details here")

    _run(monkeypatch, ["breezy-trace", "tasks", "--json"], cwd=repo)
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "tasks"
    (row,) = payload["data"]
    assert row["id"] == task_id
    assert row["title"] == "Ship it"
    assert row["details"] == "details here"
    assert row["status"] == "open"

    _run(monkeypatch, ["breezy-trace", "tasks", "--plain"], cwd=repo)
    out = capsys.readouterr().out
    assert "open" in out and "Ship it" in out and "\t" in out


def test_write_commands_do_not_accept_output_flags(capsys) -> None:
    parser = cli.build_parser()
    for argv in (
        ["note", "--json"],
        ["task", "--plain", "x"],
        ["done", "--json", "t1"],
        ["reopen", "--json", "t1"],
    ):
        with pytest.raises(SystemExit):
            parser.parse_args(argv)
    assert "unrecognized arguments" in capsys.readouterr().err


def test_plain_and_json_are_mutually_exclusive(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)

    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "projects", "--plain", "--json"])

    assert "not allowed with argument" in capsys.readouterr().err


def test_todos_import_rejects_machine_modes(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "todos", "--import", "--json"], cwd=repo)

    assert "only apply when listing" in capsys.readouterr().err


def test_focus_start_stop_and_list_roundtrip(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)

    _run(
        monkeypatch,
        ["breezy-trace", "focus", "start", "--intent", "polish the parser"],
        cwd=repo,
    )
    assert "Focus session started" in capsys.readouterr().out

    # A second start while one is open is rejected.
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "focus", "start"], cwd=repo)
    assert "already open" in capsys.readouterr().err

    _run(monkeypatch, ["breezy-trace", "focus", "stop"], cwd=repo)
    assert "Focus session ended" in capsys.readouterr().out

    _run(monkeypatch, ["breezy-trace", "focus", "list"], cwd=repo)
    out = capsys.readouterr().out
    assert "polish the parser" in out and "[ended]" in out

    # stop with nothing open reports cleanly.
    _run(monkeypatch, ["breezy-trace", "focus", "stop"], cwd=repo)
    assert "No focus session is open" in capsys.readouterr().out
    assert project.id


def test_focus_list_json_and_plain(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(monkeypatch, ["breezy-trace", "focus", "start"], cwd=repo)
    capsys.readouterr()
    _run(monkeypatch, ["breezy-trace", "focus", "list", "--json"], cwd=repo)
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "focus"
    (row,) = payload["data"]
    assert row["intent"] == ""
    assert row["ended_at_utc"] is None

    capsys.readouterr()
    _run(monkeypatch, ["breezy-trace", "focus", "list", "--plain"], cwd=repo)
    out = capsys.readouterr().out
    assert "open" in out and "\t" in out


def test_focus_requires_a_registered_project(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    unregistered = tmp_path / "plain"
    unregistered.mkdir()

    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "focus", "start"], cwd=unregistered)

    assert "not a registered Git project" in capsys.readouterr().err


def test_task_flags_priority_due_and_reopen_roundtrip(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(
        monkeypatch,
        ["breezy-trace", "task", "Ship it", "--priority", "high", "--due", "2030-01-01"],
        cwd=repo,
    )
    assert "Added task: Ship it" in capsys.readouterr().out

    _run(monkeypatch, ["breezy-trace", "tasks"], cwd=repo)
    out = capsys.readouterr().out
    assert "high" in out and "due 2030-01-01" in out

    _run(monkeypatch, ["breezy-trace", "tasks", "--plain"], cwd=repo)
    plain = capsys.readouterr().out
    assert "high" in plain and "2030-01-01" in plain and "manual" in plain

    store = JournalStore(ProjectRegistry().db_path)
    project = ProjectRegistry().list_projects()[0]
    task_id = store.list_tasks(project, "open")[0]["id"]

    _run(monkeypatch, ["breezy-trace", "done", task_id], cwd=repo)
    assert "Task marked complete." in capsys.readouterr().out
    _run(monkeypatch, ["breezy-trace", "tasks"], cwd=repo)
    assert "Ship it" not in capsys.readouterr().out  # open list is empty now

    _run(monkeypatch, ["breezy-trace", "reopen", task_id], cwd=repo)
    assert "Task reopened." in capsys.readouterr().out
    _run(monkeypatch, ["breezy-trace", "tasks"], cwd=repo)
    assert "Ship it" in capsys.readouterr().out

    # Reopening an already-open task fails cleanly.
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "reopen", task_id], cwd=repo)
    assert "No completed task matched" in capsys.readouterr().err


def test_task_rejects_bad_priority_and_due(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    with pytest.raises(SystemExit):
        _run(
            monkeypatch,
            ["breezy-trace", "task", "x", "--priority", "urgent"],
            cwd=repo,
        )
    assert "invalid choice" in capsys.readouterr().err

    with pytest.raises(ValueError, match="due date"):
        JournalStore(ProjectRegistry().db_path).add_task(
            ProjectRegistry().list_projects()[0], "x", due="soon"
        )


def test_decisions_supersede_reinstate_and_list_modes(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(monkeypatch, ["breezy-trace", "decision", "Storage", "Use JSON"], cwd=repo)
    capsys.readouterr()
    _run(
        monkeypatch,
        ["breezy-trace", "decision", "Storage v2", "Use SQLite"],
        cwd=repo,
    )
    capsys.readouterr()

    store = JournalStore(ProjectRegistry().db_path)
    project = ProjectRegistry().list_projects()[0]
    old_id = next(r["id"] for r in store.list_decisions(project) if r["title"] == "Storage")
    new_id = next(r["id"] for r in store.list_decisions(project) if r["title"] == "Storage v2")

    # supersede marks the old decision; decisions list hides it by default.
    _run(monkeypatch, ["breezy-trace", "supersede", old_id, new_id], cwd=repo)
    assert "superseded" in capsys.readouterr().out
    _run(monkeypatch, ["breezy-trace", "decisions"], cwd=repo)
    out = capsys.readouterr().out
    assert "Storage v2" in out and "Use JSON" not in out

    _run(monkeypatch, ["breezy-trace", "decisions", "--all"], cwd=repo)
    out = capsys.readouterr().out
    assert "Storage v2" in out and "Use JSON" in out and "superseded" in out

    _run(monkeypatch, ["breezy-trace", "decisions", "--plain"], cwd=repo)
    plain = capsys.readouterr().out
    assert "active" in plain and "\t" in plain

    _run(monkeypatch, ["breezy-trace", "decisions", "--json"], cwd=repo)
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "decisions"
    assert all(row["status"] == "active" for row in payload["data"])

    # reinstate brings it back; --supersedes does it at record time.
    _run(monkeypatch, ["breezy-trace", "reinstate", old_id], cwd=repo)
    assert "reinstated" in capsys.readouterr().out.lower()

    third_id = store.add_decision(project, "Third", "C")
    _run(
        monkeypatch,
        ["breezy-trace", "decision", "Fourth", "D", "--supersedes", third_id],
        cwd=repo,
    )
    assert "supersedes" in capsys.readouterr().out
    row = next(r for r in store.list_decisions(project, status="superseded") if r["id"] == third_id)
    assert row["superseded_by"] is not None

    # Bad references fail cleanly.
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "supersede", "nope", "alsono"], cwd=repo)
    assert "No match" in capsys.readouterr().err


def test_edit_pin_unpin_notes_roundtrip(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(monkeypatch, ["breezy-trace", "note", "First", "--body", "v1"], cwd=repo)
    capsys.readouterr()
    store = JournalStore(ProjectRegistry().db_path)
    project = ProjectRegistry().list_projects()[0]
    note_id = store.list_entries(project)[0]["id"]

    _run(
        monkeypatch,
        ["breezy-trace", "edit", note_id, "--title", "Renamed", "--body", "v2"],
        cwd=repo,
    )
    assert "Note updated." in capsys.readouterr().out

    _run(monkeypatch, ["breezy-trace", "pin", note_id], cwd=repo)
    assert "Note pinned." in capsys.readouterr().out
    _run(monkeypatch, ["breezy-trace", "journal"], cwd=repo)
    assert "[pinned]" in capsys.readouterr().out

    _run(monkeypatch, ["breezy-trace", "journal", "--plain"], cwd=repo)
    plain = capsys.readouterr().out
    assert "Renamed" in plain and "pinned" in plain

    _run(monkeypatch, ["breezy-trace", "unpin", note_id], cwd=repo)
    assert "Note unpinned." in capsys.readouterr().out
    _run(monkeypatch, ["breezy-trace", "journal"], cwd=repo)
    assert "[pinned]" not in capsys.readouterr().out

    # Missing IDs and empty edits fail cleanly.
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "pin", "nope"], cwd=repo)
    assert "No note matched" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "edit", note_id], cwd=repo)
    assert "needs --title and/or --body" in capsys.readouterr().err


def test_search_kind_project_filters_and_rebuild(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)
    store = JournalStore(ProjectRegistry().db_path)
    project = ProjectRegistry().list_projects()[0]
    store.add_note(project, "sqlite notes", "body")
    task_id = store.add_task(project, "sqlite migration", "details")
    store.complete_task(project, task_id)

    _run(monkeypatch, ["breezy-trace", "search", "sqlite"], cwd=repo)
    out = capsys.readouterr().out
    assert "[note]" in out and "[task]" in out

    _run(monkeypatch, ["breezy-trace", "search", "sqlite", "--kind", "task"], cwd=repo)
    out = capsys.readouterr().out
    assert "[task]" in out and "[note]" not in out

    _run(
        monkeypatch,
        ["breezy-trace", "search", "sqlite", "--project", "repo", "--plain"],
        cwd=repo,
    )
    plain = capsys.readouterr().out
    assert "repo" in plain and "\t" in plain

    _run(monkeypatch, ["breezy-trace", "search", "sqlite", "--project", "nope"], cwd=repo)
    assert "No matches." in capsys.readouterr().out

    _run(monkeypatch, ["breezy-trace", "search", "--rebuild"], cwd=repo)
    assert "Search index rebuilt" in capsys.readouterr().out

    with pytest.raises(SystemExit):
        _run(monkeypatch, ["breezy-trace", "search"], cwd=repo)
    assert "needs a query" in capsys.readouterr().err


def test_plain_escapes_tabs_and_newlines_in_fields(capsys) -> None:
    emit_rows([("a\tb", "line1\nline2", "carriage\rreturn")])
    out = capsys.readouterr().out
    assert out == "a b\tline1\\nline2\tcarriagereturn\n"


def test_emit_kv_escapes_field_values(capsys) -> None:
    emit_kv([("key", "va\tlue\nnext")])
    assert capsys.readouterr().out == "key=va lue\\nnext\n"


def test_cell_stringifies_values() -> None:
    assert cell(42) == "42"
    assert cell(None) == "None"
    assert cell(True) == "True"


def test_jsonable_handles_rows_dataclasses_and_containers() -> None:
    from breezy_trace.core.models import GitStatus

    status = GitStatus(
        branch="main",
        staged=1,
        modified=2,
        untracked=3,
        ahead=4,
        behind=5,
        clean=False,
        summary="dirty",
    )
    assert jsonable(status) == {
        "branch": "main",
        "staged": 1,
        "modified": 2,
        "untracked": 3,
        "ahead": 4,
        "behind": 5,
        "clean": False,
        "summary": "dirty",
    }
    assert jsonable(("a", 1)) == ["a", 1]
    assert jsonable({"k": status})["k"]["branch"] == "main"


def _commit_at(repo: Path, name: str, when: str) -> None:
    """Commit ``name`` with Git dates pinned to ``when`` (ISO-8601)."""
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


def test_focus_link_backfills_commits_in_the_window(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)

    # A session that ended without linking (as if Trace closed mid-flow).
    from breezy_trace.services.focus import end_focus, start_focus

    start_focus(
        project.id,
        db_path=ProjectRegistry().db_path,
        source="human:cli",
        at="2026-12-01T09:00:00+00:00",
    )
    end_focus(
        db_path=ProjectRegistry().db_path,
        source="human:cli",
        at="2026-12-01T09:30:00+00:00",
    )
    _commit_at(repo, "inside.txt", "2026-12-01T09:15:00+00:00")
    _commit_at(repo, "outside.txt", "2026-12-01T12:00:00+00:00")

    _run(monkeypatch, ["breezy-trace", "focus", "link"], cwd=repo)
    assert "Linked 1 commit" in capsys.readouterr().out

    _run(monkeypatch, ["breezy-trace", "focus", "list"], cwd=repo)
    out = capsys.readouterr().out
    assert "1 commit" in out

    # Re-running is idempotent.
    _run(monkeypatch, ["breezy-trace", "focus", "link"], cwd=repo)
    assert "Linked 0 commits" in capsys.readouterr().out


def test_focus_stop_links_commits_made_during_the_session(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(monkeypatch, ["breezy-trace", "focus", "start"], cwd=repo)
    capsys.readouterr()
    # A real commit "now" lands inside the open session's window.
    (repo / "real.txt").write_text("real", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "real.txt"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@e.com",
            "commit",
            "-q",
            "-m",
            "real work",
        ],
        check=True,
        capture_output=True,
    )
    _run(monkeypatch, ["breezy-trace", "focus", "stop"], cwd=repo)
    out = capsys.readouterr().out
    assert "Focus session ended." in out
    assert "Linked 1 commit." in out


def test_resume_shows_explainable_next_up(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)

    _run(
        monkeypatch,
        ["breezy-trace", "task", "Ship it", "--priority", "high"],
        cwd=repo,
    )
    capsys.readouterr()
    # An uncommitted file surfaces the Git-side suggestion too.
    (repo / "dirty.txt").write_text("dirty", encoding="utf-8")

    _run(monkeypatch, ["breezy-trace", "resume"], cwd=repo)
    out = capsys.readouterr().out
    assert "NEXT UP" in out
    assert "Ship it" in out
    assert "high priority" in out
    assert "uncommitted" in out
    assert "why:" in out

    _run(monkeypatch, ["breezy-trace", "resume", "--plain"], cwd=repo)
    plain = capsys.readouterr().out
    assert "next_up" in plain and "Ship it" in plain


def test_review_markdown_and_modes(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    store = JournalStore(ProjectRegistry().db_path)

    store.add_task(project, "Write the retro", priority="high")
    capsys.readouterr()

    _run(monkeypatch, ["breezy-trace", "review"], cwd=repo)
    out = capsys.readouterr().out
    assert out.startswith("# Weekly review: last 7 days")
    assert project.name in out
    assert "**Still open**" in out and "Write the retro" in out

    _run(monkeypatch, ["breezy-trace", "review", "--json"], cwd=repo)
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "review"
    assert payload["data"]["days"] == 7
    (entry,) = payload["data"]["projects"]
    assert entry["carry_over"][0]["title"] == "Write the retro"
    assert "high priority" in entry["carry_over"][0]["why"]

    _run(monkeypatch, ["breezy-trace", "review", "--days", "1", "--plain"], cwd=repo)
    plain = capsys.readouterr().out
    assert "carry_over" in plain and "Write the retro" in plain


def test_journal_writes_warn_on_credential_looking_text(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)
    aws_key = "AKIAIOSFODNN7EXAMPLE"

    _run(monkeypatch, ["breezy-trace", "note", "deploy", "--body", f"key {aws_key}"], cwd=repo)
    captured = capsys.readouterr()
    assert "Saved note" in captured.out
    assert "credential" in captured.err and "aws-access-key" in captured.err
    # The warning names the kind, never the secret itself.
    assert aws_key not in captured.err

    # Clean text stays quiet.
    _run(monkeypatch, ["breezy-trace", "note", "plain"], cwd=repo)
    assert "credential" not in capsys.readouterr().err

    _run(
        monkeypatch,
        ["breezy-trace", "decision", "Auth", "use tokens", "--context", f"ghp_{'b' * 36}"],
        cwd=repo,
    )
    assert "github-token" in capsys.readouterr().err


def test_emit_json_writes_utf8_when_redirected(tmp_path: Path) -> None:
    # Simulate a redirected Windows-style codepage stdout.
    from breezy_trace.cli.output import emit_json

    out = tmp_path / "out.txt"
    with out.open("w", encoding="cp1252") as handle:
        old = sys.stdout
        try:
            sys.stdout = handle
            emit_json("note", {"title": "caf\u00e9 \u0394"})
        finally:
            sys.stdout = old
    data = out.read_bytes()
    # UTF-8 encoded bytes for caf? (c3 a9) and ? (ce 94) must be present.
    assert b"caf\xc3\xa9" in data
    assert b"\xce\x94" in data
    text = data.decode("utf-8")
    assert "caf\u00e9" in text


def test_prompt_unicode_output_is_utf8_on_a_cp1252_stdout(tmp_path: Path, monkeypatch) -> None:
    repo = _repo(tmp_path / "repo")
    (repo / "dirty.txt").write_text("dirty\n", encoding="utf-8")
    data = tmp_path / "data"
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(data))
    ProjectRegistry().register(repo)

    env = os.environ.copy()
    env["BREEZY_TRACE_DATA_DIR"] = str(data)
    env["BREEZY_TRACE_GLYPHS"] = "full"
    env["PYTHONIOENCODING"] = "cp1252"
    src = Path(__file__).resolve().parents[1] / "src"
    env["PYTHONPATH"] = os.pathsep.join([str(src), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)

    result = subprocess.run(
        [sys.executable, "-m", "breezy_trace", "prompt", "--unicode"],
        cwd=repo,
        env=env,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    output = result.stdout.decode("utf-8")
    assert "±" in output
