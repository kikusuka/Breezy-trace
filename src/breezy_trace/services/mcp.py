"""Read-only MCP server core (ADR-006).

Newline-delimited JSON-RPC 2.0 over stdio. ``handle_message`` is a pure
request→response mapping so tests exercise the whole protocol without
subprocesses; ``cli.mcp`` owns only the stdio loop.

Every tool is read-only: it returns data Breezy Trace already stores locally
and never mutates the database, the registry, or any repository. Write tools
are deferred to M25 behind an explicit opt-in.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from breezy_trace import __version__
from breezy_trace.core.events import list_events
from breezy_trace.core.models import Project
from breezy_trace.services.actions import build_handoff
from breezy_trace.services.git import inspect_status, recent_commits
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectError, ProjectRegistry

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "breezy-trace", "version": __version__}

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_SEARCH_KINDS = ("note", "task", "decision")


def _result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _tool_text(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
        "isError": is_error,
    }


def _tool_error(message: str) -> dict[str, Any]:
    return _tool_text({"error": message}, is_error=True)


def _project_arg(registry: ProjectRegistry, spec: Any) -> Project:
    """Resolve a project by path or unique name/prefix."""
    if not isinstance(spec, str) or not spec.strip():
        raise ProjectError("A 'project' name or path is required.")
    spec = spec.strip()
    found = registry.find_by_path(Path(spec))
    if found is not None:
        return found
    projects = registry.list_projects()
    folded = spec.casefold()
    exact = [p for p in projects if p.name.casefold() == folded]
    if len(exact) == 1:
        return exact[0]
    prefixed = [p for p in projects if p.name.casefold().startswith(folded)]
    if len(prefixed) == 1:
        return prefixed[0]
    if prefixed:
        names = ", ".join(p.name for p in prefixed)
        raise ProjectError(f"Project '{spec}' is ambiguous: {names}")
    raise ProjectError(f"No registered project matches '{spec}'.")


def _optional_project(registry: ProjectRegistry, store: JournalStore, spec: Any) -> Project | None:
    if spec is None:
        return None
    return _project_arg(registry, spec)


def _jsonable_row(row: Any) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}  # noqa: SIM118


# -- Tool implementations -------------------------------------------------


def _tool_list_projects(registry: ProjectRegistry, _args: dict[str, Any]) -> Any:
    return [
        {
            "id": p.id,
            "name": p.name,
            "path": p.path,
            "last_opened_at": p.last_opened_at,
        }
        for p in registry.list_projects()
    ]


def _tool_project_status(
    registry: ProjectRegistry, store: JournalStore, args: dict[str, Any]
) -> Any:
    project = _project_arg(registry, args.get("project"))
    status = inspect_status(Path(project.path))
    tasks = store.list_tasks(project)
    open_tasks = [t for t in tasks if t["status"] == "open"]
    decisions = store.list_decisions(project, status="active")
    return {
        "project": {"id": project.id, "name": project.name, "path": project.path},
        "git": {
            "branch": status.branch,
            "staged": status.staged,
            "modified": status.modified,
            "untracked": status.untracked,
            "ahead": status.ahead,
            "behind": status.behind,
            "clean": status.clean,
            "summary": status.summary,
        },
        "counts": {
            "open_tasks": len(open_tasks),
            "done_tasks": len(tasks) - len(open_tasks),
            "active_decisions": len(decisions),
        },
    }


def _tool_search_journal(
    registry: ProjectRegistry, store: JournalStore, args: dict[str, Any]
) -> Any:
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ProjectError("'query' must be a non-empty string.")
    kinds = args.get("kind") or args.get("kinds")
    if isinstance(kinds, str):
        kinds = [kinds]
    if kinds is not None and (
        not isinstance(kinds, list) or any(k not in _SEARCH_KINDS for k in kinds)
    ):
        raise ProjectError("'kind' must be one or more of: note, task, decision.")
    project = _optional_project(registry, store, args.get("project"))
    rows = store.search_all(
        query,
        limit=_limit(args),
        kinds=kinds,
        project=project.name if project else None,
    )
    return [_jsonable_row(row) for row in rows]


def _tool_list_tasks(registry: ProjectRegistry, store: JournalStore, args: dict[str, Any]) -> Any:
    project = _project_arg(registry, args.get("project"))
    status = args.get("status")
    if status is not None and status not in ("open", "done"):
        raise ProjectError("'status' must be 'open' or 'done'.")
    rows = store.list_tasks(project, status=status)
    return [_jsonable_row(row) for row in rows[: _limit(args)]]


def _tool_list_decisions(
    registry: ProjectRegistry, store: JournalStore, args: dict[str, Any]
) -> Any:
    project = _project_arg(registry, args.get("project"))
    status = args.get("status")
    if status is not None and status not in ("active", "superseded"):
        raise ProjectError("'status' must be 'active' or 'superseded'.")
    rows = store.list_decisions(project, limit=_limit(args), status=status)
    return [_jsonable_row(row) for row in rows]


def _tool_project_activity(
    registry: ProjectRegistry, _store: JournalStore, args: dict[str, Any], db_path: Path
) -> Any:
    project = _project_arg(registry, args.get("project"))
    rows = list_events(
        project.id,
        limit=_limit(args, default=20, cap=100),
        db_path=db_path,
    )
    return [_jsonable_row(row) for row in rows]


def _tool_recent_commits(
    registry: ProjectRegistry, _store: JournalStore, args: dict[str, Any]
) -> Any:
    project = _project_arg(registry, args.get("project"))
    return recent_commits(Path(project.path), limit=_limit(args, default=10, cap=50))


def _tool_get_handoff(
    registry: ProjectRegistry, _store: JournalStore, args: dict[str, Any], db_path: Path
) -> Any:
    project = _project_arg(registry, args.get("project"))
    return {"project": project.name, "handoff": build_handoff(db_path, project)}


def _limit(args: dict[str, Any], default: int = 25, cap: int = 100) -> int:
    value = args.get("limit", default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ProjectError("'limit' must be a positive integer.")
    return min(value, cap)


_TOOL_HANDLERS = {
    "list_projects": lambda reg, store, args, db: _tool_list_projects(reg, args),
    "project_status": lambda reg, store, args, db: _tool_project_status(reg, store, args),
    "search_journal": lambda reg, store, args, db: _tool_search_journal(reg, store, args),
    "list_tasks": lambda reg, store, args, db: _tool_list_tasks(reg, store, args),
    "list_decisions": lambda reg, store, args, db: _tool_list_decisions(reg, store, args),
    "project_activity": lambda reg, store, args, db: _tool_project_activity(reg, store, args, db),
    "recent_commits": lambda reg, store, args, db: _tool_recent_commits(reg, store, args),
    "get_handoff": lambda reg, store, args, db: _tool_get_handoff(reg, store, args, db),
}

_PROJECT_PROP = {
    "type": "string",
    "description": "Registered project name (or unique prefix) or repository path.",
}
_LIMIT_PROP = {"type": "integer", "description": "Max rows to return.", "default": 25}

TOOLS = [
    {
        "name": "list_projects",
        "description": "List every project registered in Breezy Trace.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "project_status",
        "description": (
            "Git status and journal counts for one project: branch, dirty files, "
            "ahead/behind, open/done tasks, active decisions."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"project": _PROJECT_PROP},
            "required": ["project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_journal",
        "description": (
            "Full-text search across journal notes, tasks, and decisions "
            "(prefix matching, relevance-ranked)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search text."},
                "kind": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(_SEARCH_KINDS)},
                    "description": "Restrict to these kinds.",
                },
                "project": _PROJECT_PROP,
                "limit": _LIMIT_PROP,
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_tasks",
        "description": "List a project's tasks, open work first by priority.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_PROP,
                "status": {"type": "string", "enum": ["open", "done"]},
                "limit": _LIMIT_PROP,
            },
            "required": ["project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_decisions",
        "description": (
            "List a project's decisions. Active by default; superseded ones are "
            "history and excluded unless requested."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_PROP,
                "status": {"type": "string", "enum": ["active", "superseded"]},
                "limit": _LIMIT_PROP,
            },
            "required": ["project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "project_activity",
        "description": (
            "Recent timeline events for a project (commits, notes, focus "
            "sessions, hooks) with provenance."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_PROP,
                "limit": _LIMIT_PROP,
            },
            "required": ["project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "recent_commits",
        "description": "Recent commits on HEAD for a project's repository.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_PROP,
                "limit": _LIMIT_PROP,
            },
            "required": ["project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_handoff",
        "description": (
            "The project's handoff document (next up, notes, tasks, decisions, "
            "activity, commits) as markdown. Secrets are redacted before export."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"project": _PROJECT_PROP},
            "required": ["project"],
            "additionalProperties": False,
        },
    },
]

_TOOLS_BY_NAME = {tool["name"]: tool for tool in TOOLS}


def _handle_initialize(request_id: Any, _params: Any) -> dict[str, Any]:
    return _result(
        request_id,
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        },
    )


def _handle_tools_list(request_id: Any, _params: Any) -> dict[str, Any]:
    return _result(request_id, {"tools": TOOLS})


def _handle_tools_call(
    request_id: Any,
    params: Any,
    registry: ProjectRegistry,
    db_path: Path,
) -> dict[str, Any]:
    if not isinstance(params, dict):
        return _error(request_id, INVALID_PARAMS, "tools/call params must be an object.")
    name = params.get("name")
    args = params.get("arguments") or {}
    tool = _TOOLS_BY_NAME.get(name) if isinstance(name, str) else None
    if tool is None:
        return _error(request_id, INVALID_PARAMS, f"Unknown tool: {name!r}")
    if not isinstance(args, dict):
        return _error(request_id, INVALID_PARAMS, "Tool 'arguments' must be an object.")
    store = JournalStore(db_path)
    try:
        payload = _TOOL_HANDLERS[name](registry, store, args, db_path)
    except ProjectError as exc:
        return _result(request_id, _tool_error(str(exc)))
    except ValueError as exc:
        return _result(request_id, _tool_error(str(exc)))
    except Exception as exc:  # noqa: BLE001 - one bad tool call must not kill the server
        return _result(request_id, _tool_error(f"{type(exc).__name__}: {exc}"))
    return _result(request_id, _tool_text(payload))


def handle_message(
    message: Any,
    *,
    registry: ProjectRegistry,
    db_path: Path,
) -> dict[str, Any] | None:
    """Map one decoded JSON-RPC message to a response, or ``None`` for notifications."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "Expected a JSON-RPC 2.0 message object.")
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params")
    is_notification = "id" not in message

    if method == "initialize":
        response = _handle_initialize(request_id, params)
    elif method == "ping":
        response = _result(request_id, {})
    elif method == "tools/list":
        response = _handle_tools_list(request_id, params)
    elif method == "tools/call":
        response = _handle_tools_call(request_id, params, registry, db_path)
    elif isinstance(method, str) and method.startswith("notifications/"):
        return None
    else:
        if is_notification:
            return None
        return _error(request_id, METHOD_NOT_FOUND, f"Method not found: {method!r}")

    if is_notification:
        return None
    return response
