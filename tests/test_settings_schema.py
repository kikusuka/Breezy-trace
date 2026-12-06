"""Validated configuration: the settings catalogue, defaults and overrides."""

import json
from pathlib import Path

import pytest

from breezy_trace.services import settings
from breezy_trace.ui.theme import DEFAULT_THEME, THEMES


@pytest.fixture
def store(tmp_path: Path, monkeypatch) -> Path:
    target = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "settings_path", lambda: target)
    return target


def test_theme_default_matches_the_ui_default() -> None:
    """The catalogue cannot drift from the theme module's own default."""
    assert settings.spec_for("theme").default == DEFAULT_THEME


def test_theme_choices_cover_every_shipped_theme(store: Path) -> None:
    """Every theme the UI can apply must be storable through config."""
    for name in THEMES:
        settings.save_setting("theme", name)
        assert settings.effective_setting("theme") == name


def test_unknown_keys_are_rejected_on_save(store: Path) -> None:
    with pytest.raises(ValueError, match="Unknown setting"):
        settings.save_setting("not_a_setting", "on")
    assert not store.exists()


def test_flags_only_accept_on_or_off(store: Path) -> None:
    with pytest.raises(ValueError, match="on.*off"):
        settings.save_setting("exit_note", "maybe")
    settings.save_setting("exit_note", "off")
    assert settings.effective_setting("exit_note") == "off"


def test_effective_setting_falls_back_to_the_default(store: Path) -> None:
    assert settings.effective_setting("motion") == "on"
    settings.save_setting("motion", "off")
    assert settings.effective_setting("motion") == "off"
    settings.unset_setting("motion")
    assert settings.effective_setting("motion") == "on"


def test_unset_unknown_key_is_rejected(store: Path) -> None:
    with pytest.raises(ValueError, match="Unknown setting"):
        settings.unset_setting("bogus")


def test_load_settings_drops_invalid_stored_values(store: Path) -> None:
    store.write_text(
        json.dumps(
            {
                "exit_note": "maybe",  # invalid flag value
                "bogus_key": "on",  # unknown key
                "theme": "midnight",  # valid
            }
        ),
        encoding="utf-8",
    )
    assert settings.load_settings() == {"theme": "midnight"}
    assert settings.effective_setting("exit_note") == "on"


def test_settings_report_lists_user_facing_settings_only(store: Path) -> None:
    rows = settings.settings_report()
    keys = [spec.key for spec, _value, _overridden in rows]
    assert "tour_done" not in keys  # internal marker stays hidden
    assert {"theme", "motion", "exit_note"} <= set(keys)
    by_key = {spec.key: (value, overridden) for spec, value, overridden in rows}
    assert by_key["theme"] == (DEFAULT_THEME, False)
    settings.save_setting("motion", "off")
    rows = settings.settings_report()
    by_key = {spec.key: (value, overridden) for spec, value, overridden in rows}
    assert by_key["motion"] == ("off", True)
