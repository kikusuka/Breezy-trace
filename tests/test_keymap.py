"""The keymap is the single source for bindings, footer, help and palette."""

from breezy_trace.ui import keymap


def test_core_commands_are_present() -> None:
    actions = {command.action for command in keymap.COMMANDS}
    assert {
        "quit",
        "show_help",
        "command_palette",
        "goto",
        "cycle_theme",
        "search",
    } <= actions


def test_every_keyed_command_produces_exactly_one_binding() -> None:
    keyed = [command for command in keymap.COMMANDS if command.key is not None]
    produced = keymap.bindings()
    assert len(produced) == len(keyed)
    for binding, command in zip(produced, keyed, strict=True):
        assert binding.key == command.key
        assert binding.action == (command.action_string or command.action)
        assert binding.show == command.footer
        assert binding.priority == command.priority


def test_keyless_commands_are_palette_only() -> None:
    """Commands without a key must be reachable from the palette and nowhere else.

    ``help_section`` may point at NAV: help is documentation, not another way to
    trigger the command — discovery surfaces (features, doctor) belong there.
    """
    keyless = [command for command in keymap.COMMANDS if command.key is None]
    assert keyless, "expected at least the tour command to be palette-only"
    for command in keyless:
        assert command.palette in ("lobby", "project", "both")
        assert command.footer is False
        assert command.help_section in (None, keymap.NAV)
        assert command.palette_title and command.palette_help


def test_footer_keys_are_documented_in_help() -> None:
    rows = keymap.help_rows()
    documented = {key for section in rows.values() for key, _meaning in section}
    for command in keymap.COMMANDS:
        if not command.footer:
            continue
        assert command.help_section is not None, command
        assert command.help, command
        assert (command.help_key or command.key_display or command.key) in documented


def test_palette_commands_have_titles_and_help() -> None:
    for scope in ("lobby", "project"):
        commands = keymap.palette_commands(scope)
        assert commands
        for command in commands:
            assert command.palette in (scope, "both")
            assert command.palette_title or command.label, command
            assert command.palette_help or command.help, command


def test_palette_scopes_stay_in_their_lane() -> None:
    lobby_actions = {command.action for command in keymap.palette_commands("lobby")}
    project_actions = {command.action for command in keymap.palette_commands("project")}
    # Lobby-only project management never leaks into the project palette.
    assert not lobby_actions & {"new_note", "new_task", "new_decision", "complete_task"}
    # Project work never leaks into the lobby palette.
    assert not project_actions & {"open_project", "new_project", "clone_project"}


def test_project_key_hints_all_have_project_commands() -> None:
    project_commands = {
        command.key for command in keymap.COMMANDS if command.views == keymap.PROJECT_VIEWS
    } | {
        command.key
        for command in keymap.COMMANDS
        if command.views is not None and command.views <= keymap.PROJECT_VIEWS
    }
    for key in keymap.PROJECT_KEY_HINTS:
        assert key in project_commands, key


def test_stub_bindings_cover_every_project_key_hint() -> None:
    stubs = keymap.stub_bindings()
    assert len(stubs) == len(keymap.PROJECT_KEY_HINTS)
    for binding, key in zip(stubs, keymap.PROJECT_KEY_HINTS, strict=True):
        assert binding.action == f"need_project('{key}')"
        assert binding.show is False


def test_action_views_matches_the_table() -> None:
    assert keymap.action_views("new_note") == keymap.PROJECT_VIEWS
    assert keymap.action_views("open_project") == keymap.HOME_VIEWS
    assert keymap.action_views("index_code") == keymap.CODE_VIEWS
    assert keymap.action_views("index_code_any") == keymap.PROJECT_VIEWS - keymap.CODE_VIEWS
    assert keymap.action_views("backup_data_any") == keymap.ALL_VIEWS - keymap.HOME_OR_SETTINGS
    assert keymap.action_views("goto") is None  # unrestricted; goto('home') is special-cased
    assert keymap.action_views("quit") is None


def test_context_twins_cover_every_project_view_once() -> None:
    """Each context key plus its _any twin must cover all project views exactly."""
    for base in (
        "open_in",
        "run_command",
        "index_code",
        "scan_activity",
        "sync_sessions",
        "import_todos",
        "new_note_editor",
    ):
        base_views = keymap.action_views(base)
        any_views = keymap.action_views(f"{base}_any")
        assert base_views is not None and any_views is not None
        assert base_views | any_views == keymap.PROJECT_VIEWS
        assert not base_views & any_views
