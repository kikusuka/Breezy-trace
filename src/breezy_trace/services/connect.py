"""Wire Breezy Trace into AI clients (``breezy-trace connect``).

Every supported client stores MCP servers as a JSON map under an
``mcpServers`` key (or, for Claude Code, through its own ``claude mcp``
command). This module knows where each client keeps that file, merges a
``breezy-trace`` entry into it without touching anything else, and reports
what it did. Nothing here runs at import time and nothing touches the
network: connecting only writes a local config file or shells out to the
client's own CLI.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

SERVER_NAME = "breezy-trace"


class ConnectError(RuntimeError):
    """A client could not be inspected or configured."""


@dataclass(frozen=True, slots=True)
class ClientSpec:
    """One AI client Breezy Trace knows how to configure."""

    id: str
    name: str
    blurb: str
    kind: str  # "json" config file, "opencode" config file, or "claude-code" CLI
    paths: Callable[[], tuple[Path, ...]]
    command: str | None = None  # binary whose presence also means "installed"


@dataclass(frozen=True, slots=True)
class ClientStatus:
    """What we found for one client on this machine."""

    spec: ClientSpec
    installed: bool
    configured: bool
    detail: str


def _claude_desktop_paths() -> tuple[Path, ...]:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "Claude"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Claude"
    else:
        base = Path.home() / ".config" / "Claude"
    return (base / "claude_desktop_config.json",)


def _cursor_paths() -> tuple[Path, ...]:
    return (Path.home() / ".cursor" / "mcp.json",)


def _windsurf_paths() -> tuple[Path, ...]:
    return (Path.home() / ".codeium" / "windsurf" / "mcp_config.json",)


def _opencode_paths() -> tuple[Path, ...]:
    return (Path.home() / ".config" / "opencode" / "opencode.json",)


CLIENTS: tuple[ClientSpec, ...] = (
    ClientSpec(
        "claude-desktop",
        "Claude Desktop",
        "The desktop app — reads project memory in every chat.",
        "json",
        _claude_desktop_paths,
    ),
    ClientSpec(
        "claude-code",
        "Claude Code",
        "The terminal agent — configured through its own `claude mcp` command.",
        "claude-code",
        lambda: (),
        command="claude",
    ),
    ClientSpec(
        "cursor",
        "Cursor",
        "The editor — global config in ~/.cursor/mcp.json.",
        "json",
        _cursor_paths,
    ),
    ClientSpec(
        "windsurf",
        "Windsurf",
        "The editor — config in ~/.codeium/windsurf/mcp_config.json.",
        "json",
        _windsurf_paths,
    ),
    ClientSpec(
        "opencode",
        "OpenCode",
        "The terminal agent — config in ~/.config/opencode/opencode.json.",
        "opencode",
        _opencode_paths,
        command="opencode",
    ),
)


def spec_for(client_id: str) -> ClientSpec | None:
    folded = client_id.strip().casefold()
    for spec in CLIENTS:
        if spec.id == folded or spec.name.casefold() == folded:
            return spec
    return None


def _server_argv(allow_writes: bool) -> list[str]:
    """The command a client should spawn: the installed exe, or ``-m`` fallback."""
    exe = shutil.which(SERVER_NAME)
    argv = [exe, "mcp"] if exe else [sys.executable, "-m", "breezy_trace", "mcp"]
    if allow_writes:
        argv.append("--allow-writes")
    return argv


def _read_config(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ConnectError(f"{path} is not valid JSON ({error}); fix it first.") from error
    if not isinstance(data, dict):
        raise ConnectError(f"{path} must contain a JSON object.")
    return data


def _section(spec: ClientSpec) -> str:
    return "mcp" if spec.kind == "opencode" else "mcpServers"


def _configured(path: Path, spec: ClientSpec) -> bool:
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    servers = data.get(_section(spec))
    return isinstance(servers, dict) and SERVER_NAME in servers


def client_status(spec: ClientSpec) -> ClientStatus:
    """Inspect one client: installed? already wired? which file would change?"""
    if spec.kind == "claude-code":
        found = shutil.which(spec.command or "claude")
        return ClientStatus(
            spec=spec,
            installed=found is not None,
            configured=False,  # checked via `claude mcp list` only when asked
            detail=found or "claude not on PATH",
        )
    paths = spec.paths()
    target = next((p for p in paths if p.exists()), paths[0] if paths else None)
    if target is None:
        return ClientStatus(spec=spec, installed=False, configured=False, detail="no config path")
    installed = (
        target.exists()
        or target.parent.exists()
        or bool(spec.command and shutil.which(spec.command))
    )
    configured = _configured(target, spec)
    return ClientStatus(
        spec=spec,
        installed=installed,
        configured=configured,
        detail=str(target),
    )


def list_clients() -> list[ClientStatus]:
    return [client_status(spec) for spec in CLIENTS]


def any_connected() -> bool:
    """True when at least one detected client already has a breezy-trace entry."""
    return any(status.configured for status in list_clients())


def _json_target(spec: ClientSpec, *, project: Path | None) -> Path:
    """Pick the config file to write for a JSON client."""
    if spec.id == "cursor" and project is not None:
        return project / ".cursor" / "mcp.json"
    paths = spec.paths()
    existing = next((p for p in paths if p.exists()), None)
    if existing is not None:
        return existing
    if paths and paths[0].parent.exists():
        return paths[0]
    raise ConnectError(
        f"{spec.name} does not look installed (no config folder at {paths[0].parent})."
    )


def connect_json(
    spec: ClientSpec,
    *,
    allow_writes: bool = False,
    project: Path | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Merge the breezy-trace entry into a JSON client's MCP config."""
    target = _json_target(spec, project=project)
    data = _read_config(target)
    section = _section(spec)
    servers = data.get(section)
    if servers is not None and not isinstance(servers, dict):
        raise ConnectError(f"{target} has a non-object '{section}'; fix it first.")
    servers = dict(servers or {})
    argv = _server_argv(allow_writes)
    if spec.kind == "opencode":
        servers[SERVER_NAME] = {
            "type": "local",
            "command": argv,
            "enabled": True,
        }
    else:
        servers[SERVER_NAME] = {"command": argv[0], "args": argv[1:]}
    data[section] = servers
    action = "would write" if dry_run else "wrote"
    lines = [f"{action} {target}"]
    lines.append(f"  {SERVER_NAME}: {' '.join(argv)}")
    if dry_run:
        return lines
    if target.exists():
        backup = target.with_name(target.name + ".breezy-trace-bak")
        try:
            backup.write_bytes(target.read_bytes())
        except OSError as error:
            raise ConnectError(
                f"Could not back up {target} ({error}); nothing was written."
            ) from error
        lines.append(f"  backup: {backup}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    try:
        temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, target)
    except OSError as error:
        temp.unlink(missing_ok=True)
        raise ConnectError(f"Could not write {target} ({error}).") from error
    return lines


def connect_claude_code(
    spec: ClientSpec,
    *,
    allow_writes: bool = False,
    scope: str = "user",
    dry_run: bool = False,
) -> list[str]:
    """Register through ``claude mcp add`` (Claude Code's own config writer)."""
    claude = shutil.which("claude")
    if claude is None:
        raise ConnectError("`claude` is not on PATH; install Claude Code first.")
    argv = _server_argv(allow_writes)
    command = [
        claude,
        "mcp",
        "add",
        "--scope",
        scope,
        SERVER_NAME,
        "--",
        *argv,
    ]
    if dry_run:
        return [f"would run: {' '.join(command)}"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise ConnectError(f"`claude mcp add` failed: {detail}")
    return [f"registered {SERVER_NAME} with Claude Code (scope: {scope})"]


def connect_client(
    client_id: str,
    *,
    allow_writes: bool = False,
    project: Path | None = None,
    scope: str = "user",
    dry_run: bool = False,
) -> list[str]:
    """Configure one client by id/name; returns human-readable report lines."""
    spec = spec_for(client_id)
    if spec is None:
        known = ", ".join(s.id for s in CLIENTS)
        raise ConnectError(f"Unknown client '{client_id}'. Choose from: {known}.")
    if spec.kind == "claude-code":
        return connect_claude_code(spec, allow_writes=allow_writes, scope=scope, dry_run=dry_run)
    return connect_json(spec, allow_writes=allow_writes, project=project, dry_run=dry_run)
