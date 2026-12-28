"""Local preferences file. Never leaves this machine.

Every recognised setting is declared once in :data:`SETTING_SPECS` — key,
default, value kind, display section and description — and the CLI ``config``
command, the Settings view and :func:`save_setting` all validate against that
catalogue, so an unknown key or a malformed value can never be stored.
"""

import json
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from breezy_trace.core.config import data_dir

FLAG_ON = "on"
FLAG_OFF = "off"
_FLAG_VALUES = (FLAG_ON, FLAG_OFF)


@dataclass(frozen=True, slots=True)
class SettingSpec:
    """One user-facing preference and how to validate it."""

    key: str
    default: str  # effective value when the file does not override it
    kind: str  # "flag" (on/off), "choice" (enumerated) or "text" (non-empty)
    section: str  # display grouping in reports and the Settings view
    description: str
    choices: tuple[str, ...] | None = None  # required membership for kind="choice"
    hidden: bool = False  # internal state (e.g. first-run markers), not user config


SETTING_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec(
        "theme",
        "midnight",
        "choice",
        "Appearance",
        "Colour theme; cycle with T or F2 in the app.",
        # Theme names live in breezy_trace.ui.theme, which services may not
        # import; the CLI and the theme module itself check membership.
        choices=None,
    ),
    SettingSpec(
        "motion",
        FLAG_ON,
        "flag",
        "Appearance",
        "Animated intro and transitions; takes effect on the next launch.",
    ),
    SettingSpec(
        "exit_note",
        FLAG_ON,
        "flag",
        "Workflow",
        "Ask for a note when leaving a project (E toggles it on the Settings tab).",
    ),
    SettingSpec(
        "usage_log",
        FLAG_OFF,
        "flag",
        "Privacy",
        "Record what answers were returned (tokens estimated) for the savings "
        "dashboard. Local only; never leaves this machine.",
    ),
    SettingSpec(
        "usage_log_detail",
        FLAG_OFF,
        "flag",
        "Privacy",
        "Also store the queried symbol/path with each usage-log row.",
    ),
    SettingSpec(
        "usage_log_retention_days",
        "90",
        "text",
        "Privacy",
        "Delete usage-log rows older than this many days.",
    ),
    SettingSpec(
        "usage_rate_per_mtok",
        "",
        "text",
        "Privacy",
        "Optional $/million-tokens rate; enables the illustrative cost row "
        "in the savings dashboard. Empty disables it.",
    ),
    SettingSpec(
        "tour_done",
        FLAG_OFF,
        "flag",
        "Internal",
        "Set once the first-run tour has been shown or replayed.",
        hidden=True,
    ),
    SettingSpec(
        "checklist_dismissed",
        FLAG_OFF,
        "flag",
        "Internal",
        "Set when the lobby get-started checklist has been dismissed.",
        hidden=True,
    ),
)

_SPECS: dict[str, SettingSpec] = {spec.key: spec for spec in SETTING_SPECS}


def spec_for(key: str) -> SettingSpec | None:
    return _SPECS.get(key)


def settings_path() -> Path:
    return data_dir() / "settings.json"


def _valid_value(spec: SettingSpec, value: str) -> bool:
    if spec.kind == "flag":
        return value in _FLAG_VALUES
    if spec.kind == "choice":
        return bool(value) and (spec.choices is None or value in spec.choices)
    return bool(value)  # "text"


def load_settings() -> dict[str, str]:
    """Stored overrides, limited to known keys holding valid values.

    Hand-edited or stale entries that fail validation are ignored rather than
    propagated, so consumers always see sane values (or fall back to defaults).
    """
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    overrides: dict[str, str] = {}
    for key, value in data.items():
        spec = _SPECS.get(key) if isinstance(key, str) else None
        if spec is not None and isinstance(value, str) and _valid_value(spec, value):
            overrides[key] = value
    return overrides


def effective_setting(key: str) -> str:
    """The value in force for ``key``: the stored override or its default."""
    spec = _SPECS.get(key)
    if spec is None:
        raise KeyError(key)
    return load_settings().get(key, spec.default)


def save_setting(key: str, value: str) -> None:
    """Store ``value`` for ``key`` after validating it against the spec."""
    spec = _SPECS.get(key)
    if spec is None:
        raise ValueError(f"Unknown setting '{key}'. Known settings: {', '.join(_SPECS)}.")
    if not _valid_value(spec, value):
        if spec.kind == "flag":
            raise ValueError(f"Setting '{key}' must be 'on' or 'off', got '{value}'.")
        if spec.choices is not None:
            raise ValueError(
                f"Setting '{key}' must be one of {', '.join(spec.choices)}, got '{value}'."
            )
        raise ValueError(f"Setting '{key}' needs a non-empty value.")
    settings = load_settings()
    settings[key] = value
    # Preferences are a convenience; never fail the app over them.
    with suppress(OSError):
        settings_path().write_text(json.dumps(settings, indent=2), encoding="utf-8")


def unset_setting(key: str) -> None:
    """Drop any stored override so ``key`` falls back to its default."""
    if key not in _SPECS:
        raise ValueError(f"Unknown setting '{key}'.")
    settings = load_settings()
    if key in settings:
        del settings[key]
        with suppress(OSError):
            settings_path().write_text(json.dumps(settings, indent=2), encoding="utf-8")


def settings_report() -> list[tuple[SettingSpec, str, bool]]:
    """``(spec, effective value, overridden?)`` for every user-facing setting."""
    overrides = load_settings()
    return [
        (spec, overrides.get(spec.key, spec.default), spec.key in overrides)
        for spec in SETTING_SPECS
        if not spec.hidden
    ]
