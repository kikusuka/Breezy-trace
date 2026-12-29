"""Test-run memory: recording, listing and the pytest runner."""

import json
import subprocess
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.core.events import list_events
from breezy_trace.services import testrunner
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.services.testrunner import junit_counts, run_project_tests
from breezy_trace.services.testruns import TestRunStore, summarize


def make_project(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    db_path = tmp_path / "trace.sqlite3"
    project = ProjectRegistry(db_path).register(root)
    return root, project, db_path


def pytest_project(tmp_path: Path, body: str = "def test_ok():\n    assert True\n"):
    root, project, db_path = make_project(tmp_path)
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_sample.py").write_text(body, encoding="utf-8")
    return root, project, db_path


def use_current_python(monkeypatch) -> None:
    """Resolve `python -m pytest` to the interpreter running the tests."""
    monkeypatch.setattr(
        testrunner,
        "resolve_executable",
        lambda command, **_kwargs: [sys.executable, "-m", *command.args[2:]],
    )


def test_record_stores_counts_and_writes_event(tmp_path: Path) -> None:
    _root, project, db_path = make_project(tmp_path)
    store = TestRunStore(db_path)

    run_id = store.record(
        project,
        command="python -m pytest",
        exit_code=0,
        passed=10,
        failed=1,
        skipped=2,
        duration_seconds=3.5,
    )

    latest = store.latest(project)
    assert latest is not None
    assert latest["id"] == run_id
    assert latest["passed"] == 10 and latest["failed"] == 1
    events = [
        row for row in list_events(project_id=project.id, db_path=db_path) if row["kind"] == "test"
    ]
    assert len(events) == 1
    assert "10 passed" in events[0]["title"] and "1 failed" in events[0]["title"]
    assert events[0]["ref"] == run_id
    assert events[0]["source"] == "human:cli"


def test_latest_and_recent_order_and_limit(tmp_path: Path) -> None:
    _root, project, db_path = make_project(tmp_path)
    store = TestRunStore(db_path)
    for index in range(3):
        store.record(
            project,
            command="python -m pytest",
            exit_code=0,
            passed=index,
            at=None,
        )
    rows = store.recent(project, limit=2)
    assert len(rows) == 2
    assert rows[0]["finished_at"] >= rows[1]["finished_at"]
    assert store.latest(project)["id"] == rows[0]["id"]


def test_junit_counts_parses_report(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(
        '<testsuites><testsuite tests="10" failures="2" errors="1" skipped="3"/>'
        '<testsuite tests="5" failures="0" errors="0" skipped="0"/></testsuites>',
        encoding="utf-8",
    )
    assert junit_counts(report) == {
        "passed": 9,
        "failed": 2,
        "skipped": 3,
        "errors": 1,
    }
    assert junit_counts(tmp_path / "missing.xml") is None


def test_run_project_tests_records_passing_run(tmp_path: Path, monkeypatch) -> None:
    _root, project, db_path = pytest_project(tmp_path)
    use_current_python(monkeypatch)

    result = run_project_tests(db_path, project)

    assert result["exit_code"] == 0
    assert result["passed"] == 1
    assert result["failed"] == 0
    assert result["timed_out"] is False
    latest = TestRunStore(db_path).latest(project)
    assert latest is not None and latest["id"] == result["run_id"]
    assert latest["command"] == "python -m pytest"


def test_run_project_tests_records_failures(tmp_path: Path, monkeypatch) -> None:
    _root, project, db_path = pytest_project(tmp_path, "def test_bad():\n    assert False\n")
    use_current_python(monkeypatch)

    result = run_project_tests(db_path, project)

    assert result["exit_code"] != 0
    assert result["failed"] == 1
    latest = TestRunStore(db_path).latest(project)
    assert latest is not None and latest["exit_code"] != 0


def test_run_project_tests_rejects_non_pytest_project(tmp_path: Path) -> None:
    _root, project, db_path = make_project(tmp_path)
    try:
        run_project_tests(db_path, project)
    except ValueError as error:
        assert "pytest" in str(error)
    else:  # pragma: no cover
        raise AssertionError("non-pytest project accepted")


def test_cli_test_run_last_history_and_status(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    use_current_python(monkeypatch)
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    ProjectRegistry().register(root)
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_sample.py").write_text("def test_ok():\n    assert True\n")

    def run(argv: list[str]) -> str:
        monkeypatch.setattr(sys, "argv", argv)
        monkeypatch.chdir(root)
        cli.main()
        return capsys.readouterr().out

    out = run(["breezy-trace", "test", "run"])
    assert "passed" in out and "Recorded as run-" in out

    out = run(["breezy-trace", "test", "last"])
    assert "python -m pytest" in out and "1 passed" in out

    out = run(["breezy-trace", "test", "history", "--json"])
    payload = json.loads(out)
    assert payload["command"] == "test-runs"
    assert payload["data"][0]["passed"] == 1

    out = run(["breezy-trace", "status"])
    assert "Tests:" in out and "1 passed" in out


def test_summarize_handles_missing_counts() -> None:
    assert summarize(None) == ""
    line = summarize(
        {
            "command": "python -m pytest",
            "exit_code": 2,
            "passed": None,
            "failed": None,
            "skipped": None,
            "errors": None,
            "duration_seconds": 1.25,
            "finished_at": "2026-01-01T00:00:00",
        }
    )
    assert "no counts" in line and "exit 2" in line
