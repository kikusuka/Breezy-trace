import subprocess
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.services.registry import ProjectRegistry


def test_module_entrypoint_reports_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "breezy_trace", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "breezy-trace 0.3.0rc1"


def test_cli_help_lists_backup_and_inspect() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "breezy_trace", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "backup" in result.stdout
    assert "inspect" in result.stdout
    assert "restore" in result.stdout
    assert "sessions" in result.stdout
    assert "branches" in result.stdout
    assert "activity" in result.stdout
    assert "code" in result.stdout
    assert "update" in result.stdout


def test_update_help_lists_check_and_yes() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "breezy_trace", "update", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--check" in result.stdout
    assert "--yes" in result.stdout


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    return path


def _launch(monkeypatch, argv: list[str]) -> list[tuple[object, Path | None]]:
    calls: list[tuple[object, Path | None]] = []

    def record(args, project=None, unregistered_root=None):
        calls.append((project, unregistered_root))

    monkeypatch.setattr(cli, "_run_tui", record)
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    return calls


def _isolate_data(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))


def test_launch_in_unregistered_repository_opens_lobby_with_hint(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    monkeypatch.chdir(repo)

    def blocking_input(*_args, **_kwargs):
        raise AssertionError("blocking registration prompt was shown")

    monkeypatch.setattr("builtins.input", blocking_input)

    assert _launch(monkeypatch, ["breezy-trace"]) == [(None, repo.resolve())]


def test_launch_in_registered_project_opens_its_page(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    monkeypatch.chdir(repo)

    assert _launch(monkeypatch, ["breezy-trace"]) == [(project, None)]


def test_home_command_opens_lobby_with_the_same_hint(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    monkeypatch.chdir(repo)

    assert _launch(monkeypatch, ["breezy-trace", "home"]) == [(None, repo.resolve())]


def test_launch_never_opens_a_registered_home_repository(tmp_path: Path, monkeypatch) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "stray")
    ProjectRegistry().register(repo)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: repo))
    monkeypatch.chdir(repo)

    assert _launch(monkeypatch, ["breezy-trace"]) == [(None, None)]


def test_projects_marks_registered_home_folder(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "stray")
    ProjectRegistry().register(repo)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: repo))
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "projects"])

    cli.main()

    assert "stray  (home folder, not a real project)" in capsys.readouterr().out


def _run_cli(monkeypatch, argv: list[str]) -> str:
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    return ""


def test_timeline_lists_events_and_filters(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    from breezy_trace.services.journal import JournalStore

    store = JournalStore()
    store.add_note(project, "Timeline note", "body text")
    store.add_task(project, "Timeline task")

    _run_cli(monkeypatch, ["breezy-trace", "timeline"])
    out = capsys.readouterr().out
    assert "note" in out and "Timeline note" in out
    assert "human:cli" in out

    _run_cli(monkeypatch, ["breezy-trace", "timeline", "--kind", "task"])
    out = capsys.readouterr().out
    assert "Timeline task" in out and "Timeline note" not in out

    _run_cli(monkeypatch, ["breezy-trace", "timeline", "--project", "repo", "--json"])
    import json

    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "timeline"
    events = payload["data"]
    assert any(row["title"] == "Timeline note" for row in events)


def test_timeline_delete_and_restore(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    project = ProjectRegistry().register(repo)
    from breezy_trace.core.events import list_events
    from breezy_trace.services.journal import JournalStore

    JournalStore().add_note(project, "Doomed note")
    event_id = list_events(project_id=project.id)[0]["id"]

    _run_cli(monkeypatch, ["breezy-trace", "timeline", "--delete", event_id])
    assert "soft-deleted" in capsys.readouterr().out
    _run_cli(monkeypatch, ["breezy-trace", "timeline"])
    assert "Doomed note" not in capsys.readouterr().out
    _run_cli(monkeypatch, ["breezy-trace", "timeline", "--all"])
    assert "(deleted)" in capsys.readouterr().out
    _run_cli(monkeypatch, ["breezy-trace", "timeline", "--restore", event_id])
    assert "restored" in capsys.readouterr().out
    _run_cli(monkeypatch, ["breezy-trace", "timeline"])
    assert "Doomed note" in capsys.readouterr().out


def test_context_command_prints_and_writes(tmp_path: Path, monkeypatch, capsys) -> None:
    _isolate_data(monkeypatch, tmp_path)
    repo = _repo(tmp_path / "repo")
    ProjectRegistry().register(repo)
    monkeypatch.chdir(repo)

    _run_cli(monkeypatch, ["breezy-trace", "context"])
    out = capsys.readouterr().out
    assert "# repo — agent context" in out
    assert "## Commands" in out

    target = tmp_path / "AGENTS.local.md"
    _run_cli(monkeypatch, ["breezy-trace", "context", "--out", str(target)])
    assert "Wrote" in capsys.readouterr().out
    assert "agent context" in target.read_text(encoding="utf-8")
