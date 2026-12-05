"""The CLI shortcuts that open a project without naming the ``open`` command."""

import subprocess
import sys
from pathlib import Path

import pytest

from breezy_trace import cli
from breezy_trace.services.registry import ProjectError, ProjectRegistry


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    return path


def pretend_no_ancestor_repository(monkeypatch, folder: Path) -> None:
    """The system temp folder may sit inside a Git repository (for example a
    repository in the user's home). Behave like an ordinary temp folder here."""
    original = ProjectRegistry.resolve_git_root
    target = folder.resolve()

    def resolve(path):
        candidate = Path(path).expanduser().resolve()
        if candidate == target and not (candidate / ".git").exists():
            raise ProjectError(f"Not inside a Git repository: {candidate}")
        return original(path)

    monkeypatch.setattr(ProjectRegistry, "resolve_git_root", staticmethod(resolve))


def run_cli(monkeypatch, *arguments: str) -> None:
    monkeypatch.setattr(sys, "argv", ["breezy-trace", *arguments])
    cli.main()


@pytest.fixture
def opened(monkeypatch, tmp_path):
    """Run the CLI against a temporary registry and capture the project it opens."""
    import breezy_trace.services.registry as registry_module

    database = tmp_path / "trace.sqlite3"
    monkeypatch.setattr(registry_module, "database_path", lambda: database)
    seen = []
    monkeypatch.setattr(
        cli,
        "_run_tui",
        lambda args, project=None, unregistered_root=None: seen.append(project),
    )
    return ProjectRegistry(database), seen


def test_dot_opens_the_current_folder_and_registers_it(monkeypatch, tmp_path, opened) -> None:
    registry, seen = opened
    repository = make_repo(tmp_path / "current")
    monkeypatch.chdir(repository)

    run_cli(monkeypatch, ".")

    assert len(seen) == 1
    assert Path(seen[0].path) == repository.resolve()
    assert [project.name for project in registry.list_projects()] == ["current"]


def test_existing_path_opens_that_folder(monkeypatch, tmp_path, opened) -> None:
    registry, seen = opened
    repository = make_repo(tmp_path / "elsewhere")

    run_cli(monkeypatch, str(repository))

    assert len(seen) == 1
    assert Path(seen[0].path) == repository.resolve()
    assert [project.name for project in registry.list_projects()] == ["elsewhere"]


def test_plain_folder_asks_before_creating_a_repository(monkeypatch, tmp_path, opened) -> None:
    registry, seen = opened
    folder = tmp_path / "plain"
    folder.mkdir()
    pretend_no_ancestor_repository(monkeypatch, folder)
    monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")

    run_cli(monkeypatch, str(folder))

    assert (folder / ".git").is_dir()
    assert len(seen) == 1
    assert seen[0].name == "plain"


def test_plain_folder_can_be_cancelled(monkeypatch, tmp_path, opened, capsys) -> None:
    _registry, seen = opened
    folder = tmp_path / "plain"
    folder.mkdir()
    pretend_no_ancestor_repository(monkeypatch, folder)
    monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, str(folder))

    assert exit_info.value.code == 1
    assert not (folder / ".git").exists()
    assert seen == []
    assert "nothing was changed" in capsys.readouterr().err


def test_home_folder_is_refused(monkeypatch, tmp_path, opened, capsys) -> None:
    _registry, seen = opened
    home = make_repo(tmp_path / "owner-home")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(home)

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, ".")

    assert exit_info.value.code == 1
    assert "This is your home folder, not a project" in capsys.readouterr().err
    assert seen == []


def test_project_name_is_case_insensitive(monkeypatch, tmp_path, opened) -> None:
    registry, seen = opened
    project = registry.register(make_repo(tmp_path / "repo"), "Alpha Project")

    run_cli(monkeypatch, "aLpHa PrOjEcT")

    assert seen == [project]


def test_unique_project_prefix_opens_the_project(monkeypatch, tmp_path, opened) -> None:
    registry, seen = opened
    project = registry.register(make_repo(tmp_path / "repo"), "Alpha Project")

    run_cli(monkeypatch, "alp")

    assert seen == [project]


def test_ambiguous_project_name_lists_matches(monkeypatch, tmp_path, opened, capsys) -> None:
    registry, seen = opened
    registry.register(make_repo(tmp_path / "one"), "alpha-one")
    registry.register(make_repo(tmp_path / "two"), "alpha-two")

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, "alpha")

    output = capsys.readouterr().out
    assert exit_info.value.code == 1
    assert "More than one project matches" in output
    assert "alpha-one" in output and "alpha-two" in output
    assert seen == []


def test_unknown_project_name_suggests_projects(monkeypatch, tmp_path, opened, capsys) -> None:
    _registry, seen = opened

    with pytest.raises(SystemExit) as exit_info:
        run_cli(monkeypatch, "missing")

    output = capsys.readouterr().out
    assert exit_info.value.code == 1
    assert 'No registered project matches "missing"' in output
    assert "breezy-trace projects" in output
    assert seen == []


def test_command_names_still_win_over_project_names(monkeypatch, tmp_path, opened, capsys) -> None:
    registry, seen = opened
    registry.register(make_repo(tmp_path / "repo"), "projects")

    run_cli(monkeypatch, "projects")

    output = capsys.readouterr().out
    assert "projects" in output and str(tmp_path / "repo") in output
    assert seen == []


def test_trace_and_btrace_use_the_same_entry_point() -> None:
    import tomllib

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts["breezy-trace"] == "breezy_trace.cli:main"
    assert scripts["trace"] == "breezy_trace.cli:main"
    assert scripts["btrace"] == "breezy_trace.cli:main"
