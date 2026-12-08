"""Installation diagnostics: ``breezy-trace doctor``.

Read-only checks that answer "is this install healthy, and can agents reach
it?" Each check reports ``ok`` / ``warn`` / ``fail`` with a human detail.
Nothing here writes to project data; the only writes are a probe file inside
the data directory (created and removed) and a subprocess MCP handshake.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from breezy_trace import __version__
from breezy_trace.core.config import data_dir, database_path
from breezy_trace.core.database import SCHEMA_VERSION, connect
from breezy_trace.core.models import Project
from breezy_trace.services.polyglot_index import TreeSitterCodeIndex
from breezy_trace.services.registry import ProjectRegistry

MCP_PROBE_TIMEOUT = 20


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str


def _check_python() -> Check:
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    status = "ok" if sys.version_info >= (3, 11) else "warn"
    return Check("python", status, f"{version} on {sys.platform}")


def _check_data_dir() -> Check:
    path = data_dir()
    probe = path / ".doctor-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as error:
        return Check("data-dir", "fail", f"{path} is not writable: {error}")
    return Check("data-dir", "ok", str(path))


def _check_database(registry: ProjectRegistry) -> Check:
    path = registry.db_path
    if not Path(path).exists():
        return Check("database", "warn", f"{path} does not exist yet (created on first use)")
    try:
        with connect(Path(path)) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
    except Exception as error:  # noqa: BLE001 - diagnostics report anything
        return Check("database", "fail", f"{path}: {error}")
    if integrity != "ok":
        return Check("database", "fail", f"quick_check reported: {integrity}")
    if version > SCHEMA_VERSION:
        return Check(
            "database",
            "fail",
            f"schema v{version} is newer than this build supports (v{SCHEMA_VERSION})",
        )
    detail = f"{path} · schema v{version} · integrity ok"
    return Check("database", "ok" if version == SCHEMA_VERSION else "warn", detail)


def _check_git() -> Check:
    git = shutil.which("git")
    if git is None:
        return Check("git", "fail", "git not found on PATH — project features need it")
    try:
        out = subprocess.run(
            [git, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
        version = out.stdout.strip() or "unknown version"
    except (OSError, subprocess.TimeoutExpired):
        return Check("git", "warn", f"{git} found but --version failed")
    return Check("git", "ok", version)


def _check_fts5() -> Check:
    try:
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
    except sqlite3.Error:
        return Check("fts5", "warn", "FTS5 unavailable — search falls back to LIKE scans")
    return Check("fts5", "ok", "full-text search available")


def _check_code_extra() -> Check:
    if TreeSitterCodeIndex.available():
        return Check("code-extra", "ok", "tree-sitter language pack installed")
    from breezy_trace.services.updater import code_extra_hint

    return Check(
        "code-extra",
        "warn",
        f"multi-language indexing not installed ({code_extra_hint()})",
    )


def _check_projects(registry: ProjectRegistry) -> Check:
    projects = registry.list_projects()
    if not projects:
        return Check("projects", "warn", "no projects registered yet")
    problems = _project_problems(projects)
    remote = sum(1 for p in projects if p.is_remote)
    detail = f"{len(projects)} registered" + (f" ({remote} remote-only)" if remote else "")
    if problems:
        return Check("projects", "warn", f"{detail}; " + "; ".join(problems[:3]))
    return Check("projects", "ok", detail)


def _project_problems(projects: list[Project]) -> list[str]:
    problems: list[str] = []
    for project in projects:
        if project.is_remote:
            continue
        path = Path(project.path)
        if not path.exists():
            problems.append(f"{project.name}: folder missing ({project.path})")
        elif not (path / ".git").exists() and not _is_git_worktree(path):
            problems.append(f"{project.name}: not a Git repository ({project.path})")
    return problems


def _is_git_worktree(path: Path) -> bool:
    """True when ``path`` sits inside a Git worktree (e.g. a subdirectory)."""
    return any((candidate / ".git").exists() for candidate in (path, *path.parents))


def _check_install() -> Check:
    from breezy_trace.services.updater import (
        InstallMethod,
        describe_install_method,
        detect_install_method,
    )

    try:
        method = detect_install_method()
    except Exception as error:  # noqa: BLE001 - diagnostics report anything
        return Check("install", "warn", f"could not detect install method: {error}")
    detail = describe_install_method(method)
    if method is InstallMethod.EDITABLE:
        detail += " (self-update not applicable)"
    elif method is InstallMethod.STANDALONE:
        detail += " (self-update not supported; download new releases)"
    return Check("install", "ok", detail)


def _check_mcp_reach(registry: ProjectRegistry) -> Check:
    """Probe the MCP server over stdio: initialize + tools/list."""
    env = {**os.environ, "BREEZY_TRACE_DATA_DIR": str(Path(registry.db_path).parent)}
    argv = [sys.executable, "-m", "breezy_trace", "mcp"]
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=env,
        )
    except OSError as error:
        return Check("mcp-reach", "warn", f"cannot start `breezy-trace mcp`: {error}")
    try:
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "doctor", "version": "0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]
        payload = "".join(json.dumps(req) + "\n" for req in requests)
        out, _ = process.communicate(payload, timeout=MCP_PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        process.kill()
        return Check("mcp-reach", "fail", "MCP server did not answer within 20s")
    tools = 0
    for line in out.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if message.get("id") == 2:
            tools = len(message.get("result", {}).get("tools", []))
            break
    if tools == 0:
        return Check("mcp-reach", "fail", "MCP server answered but exposed no tools")
    return Check("mcp-reach", "ok", f"{tools} tools reachable over stdio")


def run_doctor(registry: ProjectRegistry | None = None) -> list[Check]:
    registry = registry or ProjectRegistry(database_path())
    checks = [
        _check_python(),
        Check("version", "ok", f"breezy-trace {__version__}"),
        _check_data_dir(),
        _check_database(registry),
        _check_git(),
        _check_fts5(),
        _check_code_extra(),
        _check_install(),
        _check_projects(registry),
        _check_mcp_reach(registry),
    ]
    return checks


def render(checks: list[Check]) -> str:
    marks = {"ok": "ok  ", "warn": "warn", "fail": "FAIL"}
    return "\n".join(f"{marks[check.status]}  {check.name:<12} {check.detail}" for check in checks)
