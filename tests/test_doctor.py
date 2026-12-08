"""Doctor diagnostics and the MCP reachability probe."""

import json
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.services.doctor import Check, render, run_doctor
from breezy_trace.services.registry import ProjectRegistry


def test_run_doctor_reports_all_checks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    from breezy_trace.core.config import database_path
    from breezy_trace.core.database import connect

    connect(database_path()).close()
    registry = ProjectRegistry(database_path())

    checks = {check.name: check for check in run_doctor(registry)}

    assert set(checks) == {
        "python",
        "version",
        "data-dir",
        "database",
        "git",
        "fts5",
        "code-extra",
        "install",
        "projects",
        "mcp-reach",
    }
    assert all(check.status in {"ok", "warn", "fail"} for check in checks.values())
    assert checks["database"].status == "ok"
    assert checks["mcp-reach"].status == "ok"
    assert "tools" in checks["mcp-reach"].detail


def test_project_problems_flags_missing_folders(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    registry = ProjectRegistry()
    missing = tmp_path / "gone"
    project = registry.register_remote("https://github.com/o/r.git")
    # A remote project is skipped; a local-looking path that vanished warns.
    from breezy_trace.services.doctor import _project_problems

    class Fake:
        def __init__(self, name, path, remote=False):
            self.name = name
            self.path = str(path)
            self.is_remote = remote

    problems = _project_problems(
        [Fake("ghost", missing), Fake("remote", "https://x/y", remote=True), project]
    )
    assert any("ghost" in problem for problem in problems)
    assert not any("remote" in problem for problem in problems)


def test_render_marks_statuses() -> None:
    text = render(
        [
            Check("a", "ok", "fine"),
            Check("b", "warn", "careful"),
            Check("c", "fail", "broken"),
        ]
    )
    assert "ok    a" in text
    assert "warn  b" in text
    assert "FAIL  c" in text


def test_cli_doctor_json_and_plain(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))

    def run(argv: list[str]) -> str:
        monkeypatch.setattr(sys, "argv", argv)
        cli.main()
        return capsys.readouterr().out

    out = run(["breezy-trace", "doctor", "--json"])
    payload = json.loads(out)
    assert payload["command"] == "doctor"
    names = {row["name"] for row in payload["data"]}
    assert "mcp-reach" in names

    out = run(["breezy-trace", "doctor", "--plain"])
    lines = out.splitlines()
    assert any(line.startswith("mcp-reach") for line in lines)


def test_cli_doctor_exits_nonzero_on_failure(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    import breezy_trace.services.doctor as doctor_module

    real = doctor_module.run_doctor

    def failing(registry=None):
        checks = real(registry)
        return [Check("broken", "fail", "simulated") if c.name == "git" else c for c in checks]

    monkeypatch.setattr(doctor_module, "run_doctor", failing)
    # cli imports run_doctor lazily inside main(), so patching the module works.
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "doctor"])
    try:
        cli.main()
    except SystemExit as exit_:
        assert exit_.code == 1
    else:  # pragma: no cover
        raise AssertionError("doctor did not fail on a failed check")
    assert "check(s) failed" in capsys.readouterr().out
