"""Opt-in, local-only usage log and savings estimates (ADR-015).

Measures what Breezy Trace returned to a caller (MCP tool result or CLI
output) and estimates what the caller might otherwise have read — whole
cited files, each counted once per session, capped at 100k estimated
tokens. Every derived number is an estimate and labelled as such.

Guarantees:

- Off by default (``usage_log`` setting); a logging failure can never
  slow, fail or alter the call it observes — ``record_usage`` swallows
  everything internally and callers may wrap it again.
- The log never leaves the machine, holds no file contents, and ``detail``
  is only stored when ``usage_log_detail`` is on.
- Nothing is written to ``events``; the table is excluded from exports by
  construction (they read curated fields only).
"""

from __future__ import annotations

import re
import uuid
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from typing import Any

from breezy_trace.core.database import connect
from breezy_trace.core.models import Project
from breezy_trace.core.time import iso_utc, utc_now
from breezy_trace.core.tokens import estimate_file_tokens, estimate_tokens
from breezy_trace.services.settings import effective_setting

BASELINE_CAP_TOKENS = 100_000
DEFAULT_RETENTION_DAYS = 90

# Source-file extensions eligible for the cited-files baseline. Anything
# else (images, binaries, lockfiles) cannot be "read whole" meaningfully.
SOURCE_EXTENSIONS = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".mts",
        ".cts",
        ".rs",
        ".go",
        ".java",
        ".cs",
        ".c",
        ".h",
        ".cpp",
        ".hpp",
        ".rb",
        ".php",
        ".md",
        ".txt",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
    }
)

_EXT_PATTERN = "|".join(sorted((ext[1:] for ext in SOURCE_EXTENSIONS), key=len, reverse=True))
_PATH_RE = re.compile(rf"[A-Za-z0-9_./\\-]+\.(?:{_EXT_PATTERN})\b")

_METHOD_NOTE = (
    "Baseline is estimated: whole cited files, each counted once per session, "
    "capped at 100k estimated tokens (ceil(size/4)). It is a counterfactual, "
    "not a measurement."
)


def usage_enabled() -> bool:
    try:
        return effective_setting("usage_log") == "on"
    except Exception:  # noqa: BLE001 - logging must never break a call
        return False


def _detail_enabled() -> bool:
    try:
        return effective_setting("usage_log_detail") == "on"
    except Exception:  # noqa: BLE001
        return False


def retention_days() -> int:
    try:
        return max(1, int(effective_setting("usage_log_retention_days")))
    except Exception:  # noqa: BLE001
        return DEFAULT_RETENTION_DAYS


def _cited_paths(text: str, root: Path) -> list[Path]:
    """Existing source files under ``root`` named by path-shaped strings."""
    base = root.resolve()
    found: list[Path] = []
    seen: set[str] = set()
    for match in _PATH_RE.finditer(text):
        token = match.group(0).replace("\\", "/")
        candidate = Path(token)
        if not candidate.is_absolute():
            candidate = base / token
        try:
            resolved = candidate.resolve()
            resolved.relative_to(base)
        except (OSError, ValueError):
            continue
        key = str(resolved)
        if key in seen or resolved.suffix.lower() not in SOURCE_EXTENSIONS:
            continue
        if not resolved.is_file():
            continue
        seen.add(key)
        found.append(resolved)
    return found


def _resolve_explicit(paths: Any, root: Path | None) -> list[Path]:
    """Explicit cited-file lists (``explicit-v1``) resolved like citations."""
    if root is None or not isinstance(paths, (list, tuple)):
        return []
    base = root.resolve()
    found: list[Path] = []
    for item in paths:
        if not isinstance(item, str):
            continue
        candidate = Path(item.replace("\\", "/"))
        if not candidate.is_absolute():
            candidate = base / candidate
        try:
            resolved = candidate.resolve()
            resolved.relative_to(base)
        except (OSError, ValueError):
            continue
        if resolved.is_file() and resolved.suffix.lower() in SOURCE_EXTENSIONS:
            found.append(resolved)
    return found


def record_usage(
    db_path: Path,
    *,
    project: Project | None,
    session: dict[str, Any],
    source: str,
    channel: str,
    name: str,
    payload_text: str,
    detail: str | None = None,
    explicit_paths: Any = None,
) -> None:
    """Append one usage row. Never raises; no-op when the log is off.

    ``session`` is the caller's per-session dict: it gains ``session_id``
    and ``_usage_seen_files`` (the once-per-session baseline dedup set).
    """
    try:
        if not usage_enabled():
            return
        session.setdefault("session_id", uuid.uuid4().hex)
        seen: set[str] = session.setdefault("_usage_seen_files", set())

        root = Path(project.path).resolve() if project is not None else None
        if explicit_paths is not None:
            method = "explicit-v1"
            cited = _resolve_explicit(explicit_paths, root)
        elif root is not None:
            method = "cited-paths-v1"
            cited = _cited_paths(payload_text, root)
        else:
            method = "cited-paths-v1"
            cited = []

        baseline = 0
        files_count = 0
        for path in cited:
            key = str(path)
            if key in seen:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            seen.add(key)
            baseline += estimate_file_tokens(size)
            files_count += 1
            if baseline >= BASELINE_CAP_TOKENS:
                baseline = BASELINE_CAP_TOKENS
                break

        stored_detail = detail[:500] if detail and _detail_enabled() else None
        row_id = uuid.uuid4().hex
        now = iso_utc(utc_now())
        cutoff = iso_utc(utc_now() - timedelta(days=retention_days()))
        with closing(connect(db_path)) as connection, connection:
            connection.execute(
                """
                INSERT INTO usage_log (
                    id, ts_utc, project_id, session_id, source, channel,
                    tool_or_command, returned_tokens, baseline_tokens,
                    baseline_method, files_count, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_id,
                    now,
                    project.id if project is not None else None,
                    str(session["session_id"]),
                    source,
                    channel,
                    name,
                    estimate_tokens(payload_text),
                    baseline,
                    method,
                    files_count,
                    stored_detail,
                ),
            )
            connection.execute("DELETE FROM usage_log WHERE ts_utc < ?", (cutoff,))
    except Exception:  # noqa: BLE001 - logging must never break the call
        return


def usage_rows(db_path: Path, *, days: int | None, project_id: str | None) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if days is not None:
        cutoff = iso_utc(utc_now() - timedelta(days=days))
        clauses.append("ts_utc >= ?")
        params.append(cutoff)
    if project_id is not None:
        clauses.append("project_id = ?")
        params.append(project_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with closing(connect(db_path)) as connection:
        rows = connection.execute(
            f"""
            SELECT id, ts_utc, project_id, session_id, source, channel,
                   tool_or_command, returned_tokens, baseline_tokens,
                   baseline_method, files_count, detail
            FROM usage_log {where} ORDER BY ts_utc
            """,
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def stats(
    db_path: Path, *, days: int | None = None, project_id: str | None = None
) -> dict[str, Any]:
    """Dashboard aggregates; every derived number is an estimate."""
    rows = usage_rows(db_path, days=days, project_id=project_id)
    agent = [r for r in rows if str(r["source"]).startswith("agent:")]
    human = [r for r in rows if not str(r["source"]).startswith("agent:")]

    def aggregate(items: list[dict[str, Any]]) -> dict[str, Any]:
        returned = sum(int(r["returned_tokens"]) for r in items)
        baseline = sum(int(r["baseline_tokens"]) for r in items)
        avoided = sum(max(0, int(r["baseline_tokens"]) - int(r["returned_tokens"])) for r in items)
        exceeded = sum(1 for r in items if int(r["returned_tokens"]) > int(r["baseline_tokens"]))
        return {
            "calls": len(items),
            "returned_tokens": returned,
            "baseline_tokens_est": baseline,
            "avoided_tokens_est": avoided,
            "ratio_est": round(avoided / returned, 3) if returned else 0.0,
            "baseline_exceeded": exceeded,
            "sessions": len({r["session_id"] for r in items}),
        }

    def group(key: str) -> list[dict[str, Any]]:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            buckets.setdefault(str(row[key] or ""), []).append(row)
        out = []
        for name, items in sorted(buckets.items()):
            agg = aggregate(items)
            agg[key] = name
            out.append(agg)
        return sorted(out, key=lambda item: -item["calls"])

    # Daily avoided estimates for the sparkline (oldest first).
    per_day: dict[str, int] = {}
    for row in rows:
        day = str(row["ts_utc"])[:10]
        per_day[day] = per_day.get(day, 0) + max(
            0, int(row["baseline_tokens"]) - int(row["returned_tokens"])
        )
    daily = [{"day": day, "avoided_est": per_day[day]} for day in sorted(per_day)]

    return {
        "generated_at": iso_utc(utc_now()),
        "days": days,
        "method_note": _METHOD_NOTE,
        "agents": aggregate(agent),
        "humans": aggregate(human),
        "by_tool": group("tool_or_command"),
        "by_source": group("source"),
        "daily_avoided_est": daily,
        "row_count": len(rows),
    }


def usage_status(db_path: Path) -> dict[str, Any]:
    """Small status block for ``breezy-trace usage status``."""
    enabled = usage_enabled()
    rows = usage_rows(db_path, days=None, project_id=None)
    return {
        "enabled": enabled,
        "detail": _detail_enabled(),
        "retention_days": retention_days(),
        "row_count": len(rows),
        "first_ts": rows[0]["ts_utc"] if rows else None,
        "last_ts": rows[-1]["ts_utc"] if rows else None,
    }


def purge(db_path: Path) -> int:
    """Delete rows older than the retention window; returns rows removed."""
    cutoff = iso_utc(utc_now() - timedelta(days=retention_days()))
    with closing(connect(db_path)) as connection, connection:
        cursor = connection.execute("DELETE FROM usage_log WHERE ts_utc < ?", (cutoff,))
        return cursor.rowcount
