"""The local ``config`` command used to turn the exit-note prompt on and off."""

import json
import sys
from pathlib import Path

import pytest

import breezy_trace.services.settings as settings_module
from breezy_trace import cli


def test_config_lists_saved_settings(tmp_path: Path, monkeypatch, capsys) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"theme": "midnight", "exit_note": "on"}), encoding="utf-8")
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config"])

    cli.main()

    output = capsys.readouterr().out
    assert "theme: midnight" in output
    assert "exit_note: on" in output


def test_config_exit_note_off_is_saved_locally(tmp_path: Path, monkeypatch, capsys) -> None:
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "exit_note", "off"])

    cli.main()

    assert json.loads(settings_file.read_text(encoding="utf-8")) == {"exit_note": "off"}
    assert "Set exit_note to off." in capsys.readouterr().out


def test_config_exit_note_on_restores_the_prompt(tmp_path: Path, monkeypatch) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"exit_note": "off"}), encoding="utf-8")
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "exit_note", "on"])

    cli.main()

    assert json.loads(settings_file.read_text(encoding="utf-8"))["exit_note"] == "on"


def test_config_lists_every_known_setting_with_effective_values(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config"])

    cli.main()

    output = capsys.readouterr().out
    assert "theme: midnight" in output
    assert "motion: on" in output
    assert "exit_note: on" in output
    assert "tour_done" not in output  # internal marker is hidden


def test_config_key_shows_detail(tmp_path: Path, monkeypatch, capsys) -> None:
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "motion"])

    cli.main()

    output = capsys.readouterr().out
    assert "motion: on" in output
    assert "default: on" in output


def test_config_rejects_unknown_keys(tmp_path: Path, monkeypatch) -> None:
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "bogus", "on"])

    with pytest.raises(SystemExit):
        cli.main()
    assert not settings_file.exists()


def test_config_rejects_invalid_flag_values(tmp_path: Path, monkeypatch) -> None:
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "exit_note", "maybe"])

    with pytest.raises(SystemExit):
        cli.main()
    assert not settings_file.exists()


def test_config_theme_accepts_shipped_names_and_rejects_bogus(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "theme", "sky"])
    cli.main()
    assert json.loads(settings_file.read_text(encoding="utf-8"))["theme"] == "sky"

    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "theme", "neon"])
    with pytest.raises(SystemExit):
        cli.main()


def test_config_default_resets_an_override(tmp_path: Path, monkeypatch, capsys) -> None:
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"motion": "off"}), encoding="utf-8")
    monkeypatch.setattr(settings_module, "settings_path", lambda: settings_file)
    monkeypatch.setattr(sys, "argv", ["breezy-trace", "config", "motion", "default"])

    cli.main()

    assert "Reset motion" in capsys.readouterr().out
    assert settings_module.load_settings() == {}
