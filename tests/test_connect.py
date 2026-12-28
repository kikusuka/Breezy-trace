"""Tests for ``breezy-trace connect`` and ``breezy-trace setup``."""

import json
import sys
from pathlib import Path

import pytest

from breezy_trace import cli
from breezy_trace.services import connect as connect_service
from breezy_trace.services import setup as setup_service
from breezy_trace.services.connect import ConnectError, connect_client, spec_for


def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


def test_spec_for_known_and_unknown() -> None:
    assert spec_for("cursor").id == "cursor"
    assert spec_for("Claude Desktop").id == "claude-desktop"
    assert spec_for("nope") is None


def test_cursor_config_merge_preserves_existing(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, monkeypatch)
    config = home / ".cursor" / "mcp.json"
    config.parent.mkdir(parents=True)
    config.write_text(
        json.dumps({"mcpServers": {"other": {"command": "x"}}, "custom": 1}),
        encoding="utf-8",
    )
    lines = connect_client("cursor")
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["custom"] == 1
    assert data["mcpServers"]["other"] == {"command": "x"}
    entry = data["mcpServers"]["breezy-trace"]
    assert entry["args"][0] == "mcp"
    assert any("breezy" in line for line in lines)
    # Idempotent: connecting again keeps a single entry.
    connect_client("cursor")
    data = json.loads(config.read_text(encoding="utf-8"))
    assert list(data["mcpServers"]) == ["other", "breezy-trace"]


def test_connect_writes_flag_and_dry_run(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, monkeypatch)
    (home / ".cursor").mkdir()
    connect_client("cursor", allow_writes=True, dry_run=True)
    assert not (home / ".cursor" / "mcp.json").exists()
    connect_client("cursor", allow_writes=True)
    data = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert "--allow-writes" in data["mcpServers"]["breezy-trace"]["args"]


def test_connect_refuses_invalid_json(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, monkeypatch)
    config = home / ".cursor" / "mcp.json"
    config.parent.mkdir(parents=True)
    config.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConnectError):
        connect_client("cursor")


def test_connect_missing_client_dir(tmp_path: Path, monkeypatch) -> None:
    _home(tmp_path, monkeypatch)
    with pytest.raises(ConnectError, match="does not look installed"):
        connect_client("windsurf")


def test_claude_code_uses_its_own_cli(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = "added"
        stderr = ""

    monkeypatch.setattr(connect_service.shutil, "which", lambda name: "/fake/claude")
    monkeypatch.setattr(
        connect_service.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Done()
    )
    lines = connect_client("claude-code", allow_writes=True, scope="local")
    assert calls and calls[0][1:3] == ["mcp", "add"]
    assert "--scope" in calls[0] and "local" in calls[0]
    assert "--allow-writes" in calls[0]
    assert any("Claude Code" in line for line in lines)


def test_claude_code_missing_binary(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(connect_service.shutil, "which", lambda name: None)
    with pytest.raises(ConnectError, match="claude"):
        connect_client("claude-code")


def test_any_connected(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, monkeypatch)
    assert not connect_service.any_connected()
    config = home / ".cursor" / "mcp.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"mcpServers": {"breezy-trace": {}}}', encoding="utf-8")
    assert connect_service.any_connected()


def test_cli_connect_check_and_dry_run(tmp_path: Path, monkeypatch, capsys) -> None:
    _home(tmp_path, monkeypatch)
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "connect", "--check"])
    cli.main()
    out = capsys.readouterr().out
    assert "Cursor" in out and "not found" in out

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "connect", "cursor", "--dry-run"])
    # No .cursor dir exists -> should fail cleanly, not write.
    try:
        cli.main()
    except SystemExit as exit_:
        assert exit_.code == 1
    else:  # pragma: no cover
        raise AssertionError("connect should fail when the client is not installed")


def test_cli_connect_all_noninteractive_errors(tmp_path: Path, monkeypatch, capsys) -> None:
    _home(tmp_path, monkeypatch)
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "stdin", _FakeTty())
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "connect"])
    with pytest.raises(SystemExit) as exit_:
        cli.main()
    assert exit_.value.code == 2
    assert "connect --check" in capsys.readouterr().err


class _FakeTty:
    def isatty(self) -> bool:
        return False


def test_setup_yes_runs_all_steps(tmp_path: Path, monkeypatch, capsys) -> None:
    home = _home(tmp_path, monkeypatch)
    data = tmp_path / "data"
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(data))
    proj = home / "proj"
    proj.mkdir()
    # A bare git repo inside the fake home so the project step registers it.
    import subprocess

    subprocess.run(["git", "init", str(proj)], check=True, capture_output=True)
    monkeypatch.chdir(proj)

    seen: dict[str, object] = {}
    real_doctor = setup_service.run_doctor

    def fake_doctor(registry=None):
        seen["doctor"] = True
        return real_doctor(registry)

    monkeypatch.setattr(setup_service, "run_doctor", fake_doctor)
    monkeypatch.setattr(
        setup_service.connect_service,
        "list_clients",
        list,
    )
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "setup", "--yes"])
    try:
        cli.main()
    except SystemExit as exit_:
        assert exit_.code in (0, 1)  # doctor may warn/fail in the sandbox
    assert seen.get("doctor") is True
    out = capsys.readouterr().out
    assert "Breezy Trace setup" in out


def test_opencode_uses_its_own_config_shape(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, monkeypatch)
    config_dir = home / ".config" / "opencode"
    config_dir.mkdir(parents=True)
    connect_client("opencode")
    data = json.loads((config_dir / "opencode.json").read_text(encoding="utf-8"))
    entry = data["mcp"]["breezy-trace"]
    assert entry["type"] == "local"
    assert entry["enabled"] is True
    assert "mcp" in entry["command"]
    # Detection sees it as configured afterwards.
    status = next(s for s in connect_service.list_clients() if s.spec.id == "opencode")
    assert status.configured


def test_connect_backs_up_existing_config(tmp_path: Path, monkeypatch) -> None:
    home = _home(tmp_path, monkeypatch)
    config = home / ".cursor" / "mcp.json"
    config.parent.mkdir(parents=True)
    original = json.dumps({"mcpServers": {"other": {"command": "x"}}})
    config.write_text(original, encoding="utf-8")
    connect_client("cursor")
    backup = config.with_name(config.name + ".breezy-trace-bak")
    assert backup.read_text(encoding="utf-8") == original
    # The live file gained the entry; the backup preserved the original bytes.
    data = json.loads(config.read_text(encoding="utf-8"))
    assert "breezy-trace" in data["mcpServers"]


def test_connect_read_only_config_fails_cleanly(tmp_path: Path, monkeypatch) -> None:
    """Windows: a read-only file blocks the write. POSIX replaces via rename
    instead, so the equivalent protection there is a read-only directory."""
    import os

    home = _home(tmp_path, monkeypatch)
    config_dir = home / ".cursor"
    config_dir.mkdir(parents=True)
    config = config_dir / "mcp.json"
    config.write_text('{"mcpServers": {}}', encoding="utf-8")
    if os.name == "nt":
        config.chmod(0o444)
        try:
            with pytest.raises(ConnectError):
                connect_client("cursor")
        finally:
            config.chmod(0o644)
    else:
        config_dir.chmod(0o555)
        try:
            with pytest.raises(ConnectError):
                connect_client("cursor")
        finally:
            config_dir.chmod(0o755)
    # The original file is untouched.
    assert json.loads(config.read_text(encoding="utf-8")) == {"mcpServers": {}}
