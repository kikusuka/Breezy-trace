"""stdio loop for the MCP server (read-only by default, ADR-006/013).

MCP's stdio transport is newline-delimited JSON-RPC 2.0: one message per
line on stdin, one response per line on stdout. Notifications produce no
output. All protocol logic lives in ``services.mcp`` so it stays testable.
"""

from __future__ import annotations

import json
import sys

from breezy_trace.services.mcp import PARSE_ERROR, handle_message
from breezy_trace.services.registry import ProjectRegistry


def _error_response(request_id: object, code: int, message: str) -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def serve(*, allow_writes: bool = False) -> int:
    """Serve MCP on stdin/stdout until EOF. Returns a process exit code.

    ``allow_writes`` enables the ADR-013 journal write tools for this session.
    """
    registry = ProjectRegistry()
    db_path = registry.db_path
    session: dict = {}
    stdin = sys.stdin
    stdout = sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = _error_response(None, PARSE_ERROR, f"Parse error: {exc}")
        else:
            response = handle_message(
                message,
                registry=registry,
                db_path=db_path,
                allow_writes=allow_writes,
                session=session,
            )
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
    return 0
