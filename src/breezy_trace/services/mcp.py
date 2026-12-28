"""MCP server core: read-only by default, opt-in journal writes (ADR-006/013).

Newline-delimited JSON-RPC 2.0 over stdio. ``handle_message`` is a pure
request→response mapping so tests exercise the whole protocol without
subprocesses; ``cli.mcp`` owns only the stdio loop.

Read tools return data Breezy Trace already stores locally and never mutate
the database, the registry, or any repository. Four narrow journal write tools
are available only when the server is started with ``--allow-writes``; they
never touch Git. All tool results are redacted for secret-like values before
they leave the server process.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from breezy_trace import __version__
from breezy_trace.core.events import list_events
from breezy_trace.core.models import Project
from breezy_trace.services.actions import build_handoff
from breezy_trace.services.git import inspect_status, recent_commits
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectError, ProjectRegistry
from breezy_trace.services.secrets import find_secrets, redact_secrets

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


def _redact_payload(value: Any) -> Any:
    """Redact secret-looking spans from tool results before they leave MCP.

    Journal text can contain credentials by accident. Read tools return that
    text to the calling agent, so we apply the same redaction used by handoff
    and context exports. Only string values are rewritten; structure is kept.
    """
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_redact_payload(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_payload(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_payload(item) for key, item in value.items()}
    return value


# -- Tool implementations -------------------------------------------------


def _tool_list_projects(registry: ProjectRegistry, _args: dict[str, Any]) -> Any:
    return [
        {
            "id": p.id,
            "name": p.name,
            "path": p.path,
            "remote": p.is_remote,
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
        "project": {
            "id": project.id,
            "name": project.name,
            "path": project.path,
            "remote": project.is_remote,
        },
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


# -- Opt-in write tools (ADR-013) ------------------------------------------

_CLIENT_SAFE = re.compile(r"[^a-z0-9_.-]+")


def _agent_source(session: dict[str, Any] | None) -> str:
    """``agent:<client>`` provenance from the MCP initialize handshake."""
    name = str((session or {}).get("client") or "mcp").lower()
    name = _CLIENT_SAFE.sub("-", name).strip("-_.")[:32] or "mcp"
    if not name[0].isalnum():
        name = "mcp"
    return f"agent:{name}"


def _write_store(db_path: Path, session: dict[str, Any] | None) -> JournalStore:
    return JournalStore(db_path, source=_agent_source(session))


def _secret_warnings(*texts: str) -> list[str]:
    """M21 guard for agent writes: warn with kinds, never the secret."""
    kinds = sorted({kind for text in texts for kind in find_secrets(text)})
    if not kinds:
        return []
    return [
        "Possible secrets detected ("
        + ", ".join(kinds)
        + "): stored locally only; exports redact secrets automatically."
    ]


def _tool_add_note(
    registry: ProjectRegistry,
    _store: JournalStore,
    args: dict[str, Any],
    db_path: Path,
    session: dict[str, Any] | None,
) -> Any:
    project = _project_arg(registry, args.get("project"))
    title = args.get("title")
    body = args.get("body") or ""
    if not isinstance(title, str) or not title.strip():
        raise ProjectError("'title' must be a non-empty string.")
    if not isinstance(body, str):
        raise ProjectError("'body' must be a string.")
    entry_id = _write_store(db_path, session).add_note(project, title, body)
    return {
        "id": entry_id,
        "kind": "note",
        "title": title.strip(),
        "warnings": _secret_warnings(title, body),
    }


def _tool_add_task(
    registry: ProjectRegistry,
    _store: JournalStore,
    args: dict[str, Any],
    db_path: Path,
    session: dict[str, Any] | None,
) -> Any:
    project = _project_arg(registry, args.get("project"))
    title = args.get("title")
    details = args.get("details") or ""
    priority = args.get("priority", "normal")
    due = args.get("due")
    if not isinstance(title, str) or not title.strip():
        raise ProjectError("'title' must be a non-empty string.")
    if not isinstance(details, str):
        raise ProjectError("'details' must be a string.")
    if priority not in ("high", "normal", "low"):
        raise ProjectError("'priority' must be high, normal or low.")
    if due is not None and not isinstance(due, str):
        raise ProjectError("'due' must be a YYYY-MM-DD string.")
    task_id = _write_store(db_path, session).add_task(
        project, title, details, priority=priority, due=due
    )
    return {
        "id": task_id,
        "kind": "task",
        "title": title.strip(),
        "warnings": _secret_warnings(title, details),
    }


def _tool_add_decision(
    registry: ProjectRegistry,
    _store: JournalStore,
    args: dict[str, Any],
    db_path: Path,
    session: dict[str, Any] | None,
) -> Any:
    project = _project_arg(registry, args.get("project"))
    title = args.get("title")
    decision = args.get("decision")
    context = args.get("context") or ""
    for name, value in (("title", title), ("decision", decision), ("context", context)):
        if not isinstance(value, str):
            raise ProjectError(f"'{name}' must be a string.")
    decision_id = _write_store(db_path, session).add_decision(project, title, decision, context)
    return {
        "id": decision_id,
        "kind": "decision",
        "title": title.strip(),
        "warnings": _secret_warnings(title, decision, context),
    }


def _tool_complete_task(
    registry: ProjectRegistry,
    _store: JournalStore,
    args: dict[str, Any],
    db_path: Path,
    session: dict[str, Any] | None,
) -> Any:
    project = _project_arg(registry, args.get("project"))
    task_id = args.get("task_id")
    if not isinstance(task_id, str) or not task_id.strip():
        raise ProjectError("'task_id' must be a non-empty string.")
    done = _write_store(db_path, session).complete_task(project, task_id.strip())
    if not done:
        raise ProjectError("No open task with that id in this project.")
    return {"id": task_id.strip(), "kind": "task", "completed": True}


_WRITE_TOOL_HANDLERS = {
    "add_note": _tool_add_note,
    "add_task": _tool_add_task,
    "add_decision": _tool_add_decision,
    "complete_task": _tool_complete_task,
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

_PROJECT_WRITE = dict(_PROJECT_PROP)
_PROJECT_WRITE["description"] += " Required for writes."

WRITE_TOOLS = [
    {
        "name": "add_note",
        "description": "Leave a journal note for the project (agent-provenance).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_WRITE,
                "title": {"type": "string"},
                "body": {"type": "string", "default": ""},
            },
            "required": ["project", "title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "add_task",
        "description": "Add an open task to the project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_WRITE,
                "title": {"type": "string"},
                "details": {"type": "string", "default": ""},
                "priority": {"type": "string", "enum": ["high", "normal", "low"]},
                "due": {"type": "string", "description": "Optional YYYY-MM-DD."},
            },
            "required": ["project", "title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "add_decision",
        "description": "Record a project decision with its rationale.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_WRITE,
                "title": {"type": "string"},
                "decision": {"type": "string"},
                "context": {"type": "string", "default": ""},
            },
            "required": ["project", "title", "decision"],
            "additionalProperties": False,
        },
    },
    {
        "name": "complete_task",
        "description": "Mark an open task done by id (see list_tasks).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": _PROJECT_WRITE,
                "task_id": {"type": "string"},
            },
            "required": ["project", "task_id"],
            "additionalProperties": False,
        },
    },
]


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


def _handle_initialize(
    request_id: Any, params: Any, session: dict[str, Any] | None
) -> dict[str, Any]:
    client_info = params.get("clientInfo") if isinstance(params, dict) else None
    if session is not None and isinstance(client_info, dict):
        name = client_info.get("name")
        if isinstance(name, str) and name.strip():
            session["client"] = name.strip()
    return _result(
        request_id,
        {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        },
    )


def _handle_tools_list(request_id: Any, allow_writes: bool) -> dict[str, Any]:
    tools = TOOLS + WRITE_TOOLS if allow_writes else TOOLS
    return _result(request_id, {"tools": tools})


def _handle_tools_call(
    request_id: Any,
    params: Any,
    registry: ProjectRegistry,
    db_path: Path,
    allow_writes: bool,
    session: dict[str, Any] | None,
) -> dict[str, Any]:
    if not isinstance(params, dict):
        return _error(request_id, INVALID_PARAMS, "tools/call params must be an object.")
    name = params.get("name")
    args = params.get("arguments") or {}
    tool = _TOOLS_BY_NAME.get(name) if isinstance(name, str) else None
    write_handler = _WRITE_TOOL_HANDLERS.get(name) if isinstance(name, str) else None
    if tool is None and write_handler is None:
        return _error(request_id, INVALID_PARAMS, f"Unknown tool: {name!r}")
    if not isinstance(args, dict):
        return _error(request_id, INVALID_PARAMS, "Tool 'arguments' must be an object.")
    if write_handler is not None:
        if not allow_writes:
            return _result(
                request_id,
                _tool_error(
                    "Write tools are disabled. Restart the server with "
                    "`breezy-trace mcp --allow-writes` to enable them (ADR-013)."
                ),
            )
        store = JournalStore(db_path)
        try:
            payload = write_handler(registry, store, args, db_path, session)
        except ProjectError as exc:
            return _result(request_id, _tool_error(str(exc)))
        except ValueError as exc:
            return _result(request_id, _tool_error(str(exc)))
        except Exception as exc:  # noqa: BLE001 - one bad tool call must not kill the server
            return _result(request_id, _tool_error(f"{type(exc).__name__}: {exc}"))
        return _result(request_id, _tool_text(_redact_payload(payload)))
    store = JournalStore(db_path)
    try:
        payload = _TOOL_HANDLERS[name](registry, store, args, db_path)
    except ProjectError as exc:
        return _result(request_id, _tool_error(str(exc)))
    except ValueError as exc:
        return _result(request_id, _tool_error(str(exc)))
    except Exception as exc:  # noqa: BLE001 - one bad tool call must not kill the server
        return _result(request_id, _tool_error(f"{type(exc).__name__}: {exc}"))
    content = _tool_text(_redact_payload(payload))
    _record_tool_usage(name, args, content, registry, db_path, session)
    return _result(request_id, content)


_FALLBACK_SESSION: dict[str, Any] = {}


def _record_tool_usage(
    name: str,
    args: Any,
    content: dict[str, Any],
    registry: ProjectRegistry,
    db_path: Path,
    session: dict[str, Any] | None,
) -> None:
    """ADR-015: log what the tool returned. Never affects the response."""
    try:
        from breezy_trace.services import usage as usage_svc

        session_state = session if session is not None else _FALLBACK_SESSION
        project = None
        spec = args.get("project") if isinstance(args, dict) else None
        if isinstance(spec, str) and spec.strip():
            try:
                project = _project_arg(registry, spec)
            except ProjectError:
                project = None
        try:
            payload_text = str(content["content"][0]["text"])
        except Exception:  # noqa: BLE001
            payload_text = json.dumps(content)
        detail = json.dumps(args, sort_keys=True)[:500] if isinstance(args, dict) else None
        usage_svc.record_usage(
            db_path,
            project=project,
            session=session_state,
            source=_agent_source(session_state),
            channel="mcp",
            name=name,
            payload_text=payload_text,
            detail=detail,
        )
    except Exception:  # noqa: BLE001 - logging must never break the call
        return


def handle_message(
    message: Any,
    *,
    registry: ProjectRegistry,
    db_path: Path,
    allow_writes: bool = False,
    session: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Map one decoded JSON-RPC message to a response, or ``None`` for notifications.

    ``allow_writes`` exposes the ADR-013 journal write tools; ``session`` is an
    optional mutable dict that captures the client's name at ``initialize``
    for ``agent:<client>`` event provenance.
    """
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "Expected a JSON-RPC 2.0 message object.")
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params")
    is_notification = "id" not in message

    if method == "initialize":
        response = _handle_initialize(request_id, params, session)
    elif method == "ping":
        response = _result(request_id, {})
    elif method == "tools/list":
        response = _handle_tools_list(request_id, allow_writes)
    elif method == "tools/call":
        response = _handle_tools_call(request_id, params, registry, db_path, allow_writes, session)
    elif isinstance(method, str) and method.startswith("notifications/"):
        return None
    else:
        if is_notification:
            return None
        return _error(request_id, METHOD_NOT_FOUND, f"Method not found: {method!r}")

    if is_notification:
        return None
    return response
