import json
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
    assert payload["data"] == [{"name": repo.name, "path": str(repo.resolve()), "warning": None}]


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
    for argv in (["note", "--json"], ["task", "--plain", "x"], ["done", "--json", "t1"]):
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
