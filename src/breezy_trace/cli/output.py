"""Machine-readable output modes for read commands: ``--plain`` and ``--json``.

``--json`` prints a versioned envelope so tools can evolve safely::

    {"version": 1, "command": "tasks", "data": [...]}

``version`` is the output schema version; ``command`` names the command that
produced the payload; ``data`` is the command's structured result. Timestamps
stay raw ISO-8601 UTC strings — machine modes never use the human
``format_when`` display.

``--plain`` prints stable tab-separated lines for scripts: ``key=value`` for
single objects, one record per line for lists, with tabs and newlines inside
fields escaped. No prose, headers, colours or decoration.
"""

import dataclasses
import json
import sqlite3
from collections.abc import Iterable
from typing import Any

SCHEMA_VERSION = 1


def jsonable(value: Any) -> Any:
    """Convert rows, dataclasses and tuples into plain JSON-serialisable data."""
    if isinstance(value, sqlite3.Row):
        return {key: jsonable(value[key]) for key in value.keys()}  # noqa: SIM118
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def utf8_stdio() -> None:
    """Prefer UTF-8 for stdout/stderr so unicode survives pipes on Windows."""
    import sys
    from contextlib import suppress

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with suppress(AttributeError, OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")


def _stdout_text(text: str) -> None:
    """Write text to stdout as UTF-8, even when redirected on Windows."""
    import sys
    from contextlib import suppress

    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        with suppress(AttributeError, OSError, ValueError):
            reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
        sys.stdout.buffer.write(b"\n")
        return
    if not text.endswith("\n"):
        sys.stdout.write("\n")


def emit_json(command: str, data: Any) -> None:
    """Print the versioned JSON envelope for ``command``."""
    payload = {"version": SCHEMA_VERSION, "command": command, "data": jsonable(data)}
    print(json.dumps(payload, indent=2))


def cell(value: Any) -> str:
    """Escape a field so it always stays on one tab-separated line."""
    return str(value).replace("\t", " ").replace("\r", "").replace("\n", "\\n")


def emit_rows(rows: Iterable[Iterable[Any]]) -> None:
    """Print tab-separated records, one per line."""
    for row in rows:
        print("\t".join(cell(field) for field in row))


def emit_kv(pairs: Iterable[tuple[str, Any]]) -> None:
    """Print ``key=value`` lines for a single-object result."""
    for key, value in pairs:
        print(f"{key}={cell(value)}")
