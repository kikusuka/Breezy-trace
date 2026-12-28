"""Opt-in usage log and savings estimates (ADR-015, M39)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from breezy_trace import cli
from breezy_trace.core.database import connect
from breezy_trace.core.tokens import estimate_file_tokens, estimate_tokens
from breezy_trace.services import usage
from breezy_trace.services.mcp import handle_message
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.services.settings import save_setting


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """platformdirs bypasses the home patch on Windows — pin the data dir."""
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))


def _project(tmp_path: Path, name: str = "proj"):
    root = tmp_path / name
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    db_path = tmp_path / "trace.sqlite3"
    project = ProjectRegistry(db_path).register(root)
    return root, project, db_path


def _enable(*keys: str) -> None:
    for key in keys or ("usage_log",):
        save_setting(key, "on")


def _rows(db_path: Path) -> list[dict]:
    return usage.usage_rows(db_path, days=None, project_id=None)


def test_estimate_tokens_is_ceil_quarters() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    assert estimate_file_tokens(0) == 0
    assert estimate_file_tokens(5) == 2


def test_record_usage_off_by_default(tmp_path: Path) -> None:
    _root, project, db_path = _project(tmp_path)
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="status",
        payload_text="hello",
    )
    assert _rows(db_path) == []


def test_record_usage_writes_row_with_cited_baseline(tmp_path: Path) -> None:
    root, project, db_path = _project(tmp_path)
    _enable()
    source = root / "src"
    source.mkdir()
    (source / "a.py").write_text("x = 1\n" * 100, encoding="utf-8")
    payload = "See src/a.py for details. " * 20

    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="agent:test",
        channel="mcp",
        name="project_status",
        payload_text=payload,
    )

    rows = _rows(db_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["source"] == "agent:test" and row["channel"] == "mcp"
    assert row["tool_or_command"] == "project_status"
    assert row["project_id"] == project.id
    assert row["returned_tokens"] == estimate_tokens(payload)
    assert row["baseline_method"] == "cited-paths-v1"
    assert row["files_count"] == 1
    assert row["baseline_tokens"] == estimate_file_tokens((source / "a.py").stat().st_size)
    assert row["detail"] is None


def test_baseline_counts_each_file_once_per_session(tmp_path: Path) -> None:
    root, project, db_path = _project(tmp_path)
    _enable()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    session: dict = {}
    for _ in range(2):
        usage.record_usage(
            db_path,
            project=project,
            session=session,
            source="human:cli",
            channel="cli",
            name="search",
            payload_text="a.py",
        )
    rows = _rows(db_path)
    assert [row["baseline_tokens"] for row in rows] == [
        estimate_file_tokens((root / "a.py").stat().st_size),
        0,
    ]
    assert rows[0]["session_id"] == rows[1]["session_id"]


def test_baseline_is_capped(tmp_path: Path) -> None:
    root, project, db_path = _project(tmp_path)
    _enable()
    big = root / "big.py"
    big.write_text("x" * 500_000, encoding="utf-8")
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="handoff",
        payload_text="big.py",
    )
    assert _rows(db_path)[0]["baseline_tokens"] == usage.BASELINE_CAP_TOKENS


def test_explicit_paths_use_explicit_method(tmp_path: Path) -> None:
    root, project, db_path = _project(tmp_path)
    _enable()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="code-impact",
        payload_text="no paths here",
        explicit_paths=["a.py", "missing.py"],
    )
    row = _rows(db_path)[0]
    assert row["baseline_method"] == "explicit-v1"
    assert row["files_count"] == 1


def test_detail_only_when_enabled(tmp_path: Path) -> None:
    _root, project, db_path = _project(tmp_path)
    _enable("usage_log")
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="search",
        payload_text="x",
        detail="secret-query",
    )
    assert _rows(db_path)[0]["detail"] is None

    save_setting("usage_log_detail", "on")
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="search",
        payload_text="x",
        detail="secret-query",
    )
    assert _rows(db_path)[1]["detail"] == "secret-query"


def test_purge_respects_retention(tmp_path: Path) -> None:
    _root, project, db_path = _project(tmp_path)
    _enable()
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="status",
        payload_text="x",
    )
    with connect(db_path) as connection, connection:
        connection.execute("UPDATE usage_log SET ts_utc = '2000-01-01T00:00:00+00:00'")
    save_setting("usage_log_retention_days", "30")
    assert usage.purge(db_path) == 1
    assert _rows(db_path) == []


def test_stats_splits_agents_and_humans(tmp_path: Path) -> None:
    _root, project, db_path = _project(tmp_path)
    _enable()
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="agent:claude",
        channel="mcp",
        name="get_handoff",
        payload_text="a" * 400,
    )
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="status",
        payload_text="b" * 40,
    )
    data = usage.stats(db_path)
    assert data["agents"]["calls"] == 1
    assert data["humans"]["calls"] == 1
    assert data["agents"]["returned_tokens"] == 100
    assert data["humans"]["returned_tokens"] == 10
    assert {item["source"] for item in data["by_source"]} == {"agent:claude", "human:cli"}
    assert "estimated" in data["method_note"]


def test_record_usage_never_raises(tmp_path: Path) -> None:
    _root, project, _db = _project(tmp_path)
    _enable()
    bad_path = tmp_path / "not-a-db"  # a directory? use a path that cannot connect
    bad_path.mkdir()
    usage.record_usage(
        bad_path,
        project=project,
        session={},
        source="human:cli",
        channel="cli",
        name="status",
        payload_text="x",
    )  # must not raise even though connect() will fail


def test_mcp_tool_call_is_logged_with_agent_source(tmp_path: Path) -> None:
    _root, project, db_path = _project(tmp_path)
    _enable()
    registry = ProjectRegistry(db_path)
    session: dict = {}
    handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "Test Client"}},
        },
        registry=registry,
        db_path=db_path,
        session=session,
    )
    response = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_projects", "arguments": {}},
        },
        registry=registry,
        db_path=db_path,
        session=session,
    )
    assert response["result"]["content"]
    rows = _rows(db_path)
    assert len(rows) == 1
    assert rows[0]["channel"] == "mcp"
    assert rows[0]["source"] == "agent:test-client"
    assert rows[0]["tool_or_command"] == "list_projects"
    assert rows[0]["returned_tokens"] > 0


def test_mcp_logging_failure_never_breaks_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, project, db_path = _project(tmp_path)
    _enable()
    registry = ProjectRegistry(db_path)

    def boom(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(usage, "record_usage", boom)
    response = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "list_projects", "arguments": {}},
        },
        registry=registry,
        db_path=db_path,
        session={},
    )
    assert response["result"]["content"][0]["text"]


def _cli_project(tmp_path: Path, monkeypatch) -> tuple[Path, object, Path]:
    """Project registered in the default data dir, like a real CLI run."""
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "proj"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    project = ProjectRegistry().register(root)
    return root, project, ProjectRegistry().db_path


def test_cli_read_command_is_logged(tmp_path: Path, monkeypatch, capsys) -> None:
    _root, project, db_path = _cli_project(tmp_path, monkeypatch)
    _enable()
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "projects"])
    monkeypatch.chdir(project.path)
    cli.main()
    capsys.readouterr()
    rows = _rows(db_path)
    assert len(rows) == 1
    assert rows[0]["channel"] == "cli" and rows[0]["source"] == "human:cli"
    assert rows[0]["tool_or_command"] == "projects"


def test_cli_mutation_is_not_logged(tmp_path: Path, monkeypatch, capsys) -> None:
    root, project, db_path = _cli_project(tmp_path, monkeypatch)
    _enable()
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "note", "hello", "world"])
    monkeypatch.chdir(project.path)
    cli.main()
    capsys.readouterr()
    assert _rows(db_path) == []


def test_stats_and_usage_cli(tmp_path: Path, monkeypatch, capsys) -> None:
    _root, project, db_path = _cli_project(tmp_path, monkeypatch)
    _enable()
    usage.record_usage(
        db_path,
        project=project,
        session={},
        source="agent:x",
        channel="mcp",
        name="get_handoff",
        payload_text="z" * 400,
    )

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "stats"])
    cli.main()
    out = capsys.readouterr().out
    assert "USAGE" in out and "estimated" in out

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "stats", "--json"])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "stats"
    assert payload["data"]["agents"]["calls"] == 1

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "stats", "--plain"])
    cli.main()
    assert "agents\t1" in capsys.readouterr().out

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "usage", "status"])
    cli.main()
    assert "usage log: on" in capsys.readouterr().out

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "usage", "status", "--plain"])
    cli.main()
    assert "enabled\tTrue" in capsys.readouterr().out

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "usage", "export"])
    cli.main()
    exported_plain = capsys.readouterr().out
    assert "agent:x" in exported_plain and "get_handoff" in exported_plain

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "usage", "export", "--json"])
    cli.main()
    exported = json.loads(capsys.readouterr().out)
    assert exported["command"] == "usage-export"
    assert len(exported["data"]) == 1
