"""Tests for the read-only MCP server (ADR-006)."""

import io
import json
import subprocess
from pathlib import Path

import pytest

from breezy_trace.cli.mcp import serve
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.mcp import (
    INVALID_PARAMS,
    METHOD_NOT_FOUND,
    PROTOCOL_VERSION,
    handle_message,
)
from breezy_trace.services.registry import ProjectRegistry


def registered_project(tmp_path: Path, name: str = "proj"):
    repo = tmp_path / name
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    return ProjectRegistry(tmp_path / "trace.sqlite3").register(repo)


def ctx(tmp_path: Path):
    db = tmp_path / "trace.sqlite3"
    registry = ProjectRegistry(db)
    return registry, db


def call(request_id, method, params=None, registry=None, db_path=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return handle_message(message, registry=registry, db_path=db_path)


def tool_payload(response):
    return json.loads(response["result"]["content"][0]["text"])


def test_initialize_and_ping(tmp_path: Path) -> None:
    registry, db = ctx(tmp_path)
    response = call(1, "initialize", registry=registry, db_path=db)
    result = response["result"]
    assert result["protocolVersion"] == PROTOCOL_VERSION
    assert result["serverInfo"]["name"] == "breezy-trace"
    assert result["capabilities"]["tools"]

    assert call(2, "ping", registry=registry, db_path=db)["result"] == {}


def test_notifications_produce_no_response(tmp_path: Path) -> None:
    registry, db = ctx(tmp_path)
    note = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert handle_message(note, registry=registry, db_path=db) is None
    # Unknown notification methods are also silent.
    other = {"jsonrpc": "2.0", "method": "notifications/bogus"}
    assert handle_message(other, registry=registry, db_path=db) is None


def test_invalid_messages(tmp_path: Path) -> None:
    registry, db = ctx(tmp_path)
    assert handle_message("nope", registry=registry, db_path=db)["error"]["code"] == -32600
    assert (
        handle_message({"jsonrpc": "1.0"}, registry=registry, db_path=db)["error"]["code"] == -32600
    )
    missing = {"jsonrpc": "2.0", "id": 1}
    response = handle_message(missing, registry=registry, db_path=db)
    assert response["error"]["code"] == METHOD_NOT_FOUND


def test_tools_list_exposes_read_only_tools(tmp_path: Path) -> None:
    registry, db = ctx(tmp_path)
    tools = call(1, "tools/list", registry=registry, db_path=db)["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert names == {
        "list_projects",
        "project_status",
        "search_journal",
        "list_tasks",
        "list_decisions",
        "project_activity",
        "recent_commits",
        "get_handoff",
    }
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"
        assert "write" not in tool["name"]


def test_list_projects_and_project_status(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    registry, db = ctx(tmp_path)
    store = JournalStore(db)
    store.add_task(project, "ship it", "details", priority="high")
    store.add_decision(project, "SQLite", "Use SQLite for storage")

    projects = tool_payload(
        call(1, "tools/call", {"name": "list_projects", "arguments": {}}, registry, db)
    )
    assert [p["name"] for p in projects] == [project.name]

    status = tool_payload(
        call(
            2,
            "tools/call",
            {"name": "project_status", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert status["project"]["id"] == project.id
    assert status["git"]["branch"]
    assert status["counts"] == {
        "open_tasks": 1,
        "done_tasks": 0,
        "active_decisions": 1,
    }


def test_project_resolution_by_path_prefix_and_errors(tmp_path: Path) -> None:
    registered_project(tmp_path, "alpha-one")
    registered_project(tmp_path, "alpha-two")
    registry, db = ctx(tmp_path)

    # Unique prefix resolves; ambiguous prefix errors inside the tool result.
    ok = call(
        1,
        "tools/call",
        {"name": "list_tasks", "arguments": {"project": "alpha-one"}},
        registry,
        db,
    )
    assert ok["result"]["isError"] is False
    bad = call(
        2,
        "tools/call",
        {"name": "list_tasks", "arguments": {"project": "alpha"}},
        registry,
        db,
    )
    assert bad["result"]["isError"] is True
    assert "ambiguous" in tool_payload(bad)["error"]

    missing = call(
        3,
        "tools/call",
        {"name": "list_tasks", "arguments": {}},
        registry,
        db,
    )
    assert missing["result"]["isError"] is True


def test_search_tasks_decisions_activity_commits_handoff(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    registry, db = ctx(tmp_path)
    store = JournalStore(db)
    store.add_note(project, "Deploy runbook", "rollback steps inside")
    store.add_task(project, "Rotate deploy keys", "remember the vault")
    store.add_decision(project, "Postgres", "Managed instance over self-host")

    found = tool_payload(
        call(
            1,
            "tools/call",
            {
                "name": "search_journal",
                "arguments": {"query": "deploy", "kind": ["note", "task"]},
            },
            registry,
            db,
        )
    )
    assert {row["kind"] for row in found} == {"note", "task"}

    tasks = tool_payload(
        call(
            2,
            "tools/call",
            {"name": "list_tasks", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert tasks[0]["title"] == "Rotate deploy keys"

    decisions = tool_payload(
        call(
            3,
            "tools/call",
            {"name": "list_decisions", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert decisions[0]["title"] == "Postgres"
    assert decisions[0]["status"] == "active"

    activity = tool_payload(
        call(
            4,
            "tools/call",
            {"name": "project_activity", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert activity and all(row["project_id"] == project.id for row in activity)

    commits = tool_payload(
        call(
            5,
            "tools/call",
            {"name": "recent_commits", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert commits == []  # repo has no commits yet

    handoff = tool_payload(
        call(
            6,
            "tools/call",
            {"name": "get_handoff", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert "Rotate deploy keys" in handoff["handoff"]
    assert "Postgres" in handoff["handoff"]


def test_unknown_tool_and_bad_arguments(tmp_path: Path) -> None:
    registry, db = ctx(tmp_path)
    response = call(1, "tools/call", {"name": "delete_everything", "arguments": {}}, registry, db)
    assert response["error"]["code"] == INVALID_PARAMS

    response = call(
        2,
        "tools/call",
        {"name": "search_journal", "arguments": {"query": "x", "limit": "lots"}},
        registry,
        db,
    )
    assert response["result"]["isError"] is True
    assert "limit" in tool_payload(response)["error"]


def test_stdio_serve_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path))
    project = registered_project(tmp_path)

    stdin = io.StringIO(
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "list_projects", "arguments": {}},
                    }
                ),
                "not json at all",
                "",
            ]
        )
    )
    stdout = io.StringIO()
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    assert serve() == 0

    lines = [line for line in stdout.getvalue().splitlines() if line]
    assert len(lines) == 3  # initialize + tools/call + parse error; notification silent
    first = json.loads(lines[0])
    assert first["result"]["serverInfo"]["name"] == "breezy-trace"
    second = json.loads(lines[1])
    assert tool_payload(second)[0]["name"] == project.name
    third = json.loads(lines[2])
    assert third["error"]["code"] == -32700


# -- M25: opt-in write tools (ADR-013) --------------------------------------


def _init_with_client(registry, db, client="test-agent"):
    session = {}
    handle_message(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "clientInfo": {"name": client},
            },
        },
        registry=registry,
        db_path=db,
        session=session,
    )
    return session


def test_write_tools_hidden_and_rejected_without_flag(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    registry, db = ctx(tmp_path)
    _init_with_client(registry, db)

    tools = call(1, "tools/list", registry=registry, db_path=db)["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert "add_note" not in names and "complete_task" not in names

    response = call(
        2,
        "tools/call",
        {
            "name": "add_note",
            "arguments": {"project": project.name, "title": "sneaky"},
        },
        registry,
        db,
    )
    assert response["result"]["isError"] is True
    assert "--allow-writes" in tool_payload(response)["error"]
    # Nothing was written.
    assert JournalStore(db).list_entries(project) == []


def test_write_tools_roundtrip_with_provenance_and_warnings(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    registry, db = ctx(tmp_path)
    session = _init_with_client(registry, db, client="My Agent!")

    tools = handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        registry=registry,
        db_path=db,
        allow_writes=True,
        session=session,
    )["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert {"add_note", "add_task", "add_decision", "complete_task"} <= names

    def write(name, arguments, request_id):
        return handle_message(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            registry=registry,
            db_path=db,
            allow_writes=True,
            session=session,
        )

    note = tool_payload(write("add_note", {"project": project.name, "title": "Agent note"}, 2))
    assert note["kind"] == "note" and note["warnings"] == []

    task = tool_payload(
        write(
            "add_task",
            {"project": project.name, "title": "Agent task", "priority": "high"},
            3,
        )
    )
    tool_payload(
        write(
            "add_decision",
            {
                "project": project.name,
                "title": "Agent call",
                "decision": "Ship it",
            },
            4,
        )
    )

    # JournalStore sees the writes…
    store = JournalStore(db)
    assert [row["title"] for row in store.list_entries(project)] == ["Agent note"]
    assert store.list_tasks(project, "open")[0]["title"] == "Agent task"
    assert store.list_decisions(project)[0]["title"] == "Agent call"

    # …and the timeline carries honest agent provenance.
    from breezy_trace.core.events import list_events

    sources = {
        row["source"]
        for row in list_events(project_id=project.id, db_path=db)
        if row["kind"] in {"note", "task", "decision"}
    }
    assert sources == {"agent:my-agent"}

    # complete_task works and reports unknown ids as tool errors.
    done = tool_payload(
        write(
            "complete_task",
            {"project": project.name, "task_id": task["id"]},
            5,
        )
    )
    assert done["completed"] is True
    bad = write(
        "complete_task",
        {"project": project.name, "task_id": "nope"},
        6,
    )
    assert bad["result"]["isError"] is True


def test_write_tools_warn_on_secrets_without_blocking(tmp_path: Path) -> None:
    project = registered_project(tmp_path)
    registry, db = ctx(tmp_path)
    session = _init_with_client(registry, db)
    response = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "add_note",
                "arguments": {
                    "project": project.name,
                    "title": "Creds",
                    "body": "aws key AKIAIOSFODNN7EXAMPLE here",
                },
            },
        },
        registry=registry,
        db_path=db,
        allow_writes=True,
        session=session,
    )
    payload = tool_payload(response)
    assert payload["warnings"] and "aws" in payload["warnings"][0].lower()
    # The secret text itself never appears in the warning.
    assert "AKIAIOSFODNN7EXAMPLE" not in payload["warnings"][0]
    # …but it was still stored locally (guard warns, does not block).
    assert JournalStore(db).list_entries(project)[0]["title"] == "Creds"


def test_read_tools_redact_secrets_from_journal_text(tmp_path: Path) -> None:
    """MCP read tools must not leak stored credentials (ported from review findings)."""
    project = registered_project(tmp_path)
    registry, db = ctx(tmp_path)
    store = JournalStore(db)
    aws_key = "AKIAIOSFODNN7EXAMPLE"
    github_token = "ghp_" + "a" * 36

    store.add_note(project, "deploy note", f"use {aws_key} for deploy")
    store.add_task(project, "rotate key", f"old token {github_token}")
    store.add_decision(project, "creds", f"keep {aws_key}", f"see {github_token}")

    secret_values = [aws_key, github_token]

    def assert_redacted(payload, label):
        blob = json.dumps(payload)
        for secret in secret_values:
            assert secret not in blob, f"{label} leaked a secret"
        assert "[redacted]" in blob, f"{label} did not redact"

    found = tool_payload(
        call(
            1,
            "tools/call",
            {"name": "search_journal", "arguments": {"query": "deploy"}},
            registry,
            db,
        )
    )
    assert found
    assert_redacted(found, "search_journal")

    tasks = tool_payload(
        call(
            2,
            "tools/call",
            {"name": "list_tasks", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert tasks
    assert_redacted(tasks, "list_tasks")

    decisions = tool_payload(
        call(
            3,
            "tools/call",
            {"name": "list_decisions", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert decisions
    assert_redacted(decisions, "list_decisions")

    activity = tool_payload(
        call(
            4,
            "tools/call",
            {"name": "project_activity", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert activity
    assert_redacted(activity, "project_activity")

    handoff = tool_payload(
        call(
            5,
            "tools/call",
            {"name": "get_handoff", "arguments": {"project": project.name}},
            registry,
            db,
        )
    )
    assert_redacted(handoff, "get_handoff")
