"""Regression checks for the central user-facing copy catalogue."""

from pathlib import Path

from breezy_trace.ui import copy


def test_copy_catalogue_keeps_help_sections_and_next_actions() -> None:
    sections = {title for title, _rows in copy.HELP_KEYS}
    assert {
        "Navigate",
        "Do things (inside a project)",
        "Also from the shell",
        "Reading the screen",
    } <= sections
    meanings = "\n".join(meaning for _title, rows in copy.HELP_KEYS for _key, meaning in rows)
    assert "breezy-trace register PATH" in meanings
    assert "CLI: breezy-trace backup" in meanings


def test_copy_catalogue_uses_the_product_voice() -> None:
    messages = [
        copy.PRIVACY_PROMISE,
        copy.NOTE_NOT_SAVED,
        copy.PROJECT_GONE,
        copy.NO_PROJECT,
        copy.NEW_NOTE_HINT,
        copy.NEW_DECISION_HINT,
    ]
    assert all("!" not in message and "Oops" not in message for message in messages)
    assert "try again" in copy.NOTE_NOT_SAVED.lower()
    assert "choose" in copy.NO_PROJECT.lower()


def test_shared_ui_surfaces_use_the_copy_catalogue() -> None:
    source_root = Path(__file__).parents[1] / "src" / "breezy_trace"
    app_source = (source_root / "ui" / "app.py").read_text(encoding="utf-8")
    actions_source = (source_root / "ui" / "actions.py").read_text(encoding="utf-8")
    screens_source = (source_root / "ui" / "screens" / "dialogs.py").read_text(encoding="utf-8")
    intro_source = (source_root / "ui" / "screens" / "intro.py").read_text(encoding="utf-8")

    assert "from breezy_trace.ui import copy as ui_copy" in app_source
    assert "from breezy_trace.ui import copy as ui_copy" in screens_source
    assert "from breezy_trace.ui import copy as ui_copy" in intro_source
    assert "HELP_KEYS =" not in screens_source
    assert 'PaletteAction("Help"' not in actions_source
    assert 'yield Button("Save"' not in screens_source
    assert '"any key to skip"' not in intro_source
