"""Breezy Trace themes and Git-state presentation rules.

Colour carries meaning here, never decoration: green is clean, amber is uncommitted
work, coral needs attention, blue is Breezy identity and unpushed commits, violet marks
decisions, teal marks agent-sourced entries, and soft amber is a warning. Four themes
ship: ``midnight`` (dark navy, the default), ``sky`` (pale ice light theme with
ocean-blue accents), ``contrast`` (high contrast black/white with a yellow focus
ring) and ``mono`` (achromatic, no colour at all). ``mono`` is selected
automatically when ``NO_COLOR`` is set or the terminal reports ``TERM=dumb``.

``PALETTE``, ``HEAT``, ``BLUE_RAMP``, ``LOGO_ROW_COLORS`` and ``CATEGORY`` are mutated
in place by :func:`apply_theme`, so every module that imported them sees the active theme.
"""

import os

from breezy_trace.core.models import GitStatus
from breezy_trace.ui.theme.glyphs import glyph

THEMES: dict[str, dict] = {
    "sky": {
        "label": "Breezy Light (pale ice)",
        "light": True,
        "palette": {
            "bg": "#F0F9FF",
            "surface": "#E0F2FE",
            "raised": "#BAE6FD",
            "border": "#0284C7",
            "border-focus": "#075985",
            "text": "#0F172A",
            "muted": "#475569",
            "faint": "#64748B",
            "primary": "#075985",
            "accent": "#1D4ED8",
            "ice": "#0C4A6E",
            "clean": "#166534",
            "dirty": "#9A3412",
            "danger": "#B91C1C",
            "ahead": "#075985",
            "decision": "#6D28D9",
            "agent": "#115E59",
            "warning": "#854D0E",
        },
        "heat": ("#E0F2FE", "#BAE6FD", "#7DD3FC", "#38BDF8", "#0369A1"),
        "ramp": ("#38BDF8", "#0284C7", "#0369A1", "#075985", "#0C4A6E"),
        "logo": ("#082F49", "#0C4A6E", "#075985", "#0369A1", "#0284C7"),
        "category": ("#2563EB", "#7C3AED", "#0D9488", "#DB2777", "#EA580C", "#475569"),
    },
    "midnight": {
        "label": "Breezy Dark (website navy)",
        "light": False,
        "palette": {
            "bg": "#04122E",
            "surface": "#0A1E45",
            "raised": "#133070",
            "border": "#6A83B0",
            "border-focus": "#6DD5DD",
            "text": "#E8F0FF",
            "muted": "#9DB1D6",
            "faint": "#6C84B0",
            "primary": "#5B9DFF",
            "accent": "#BFF3F6",
            "ice": "#6DD5DD",
            "clean": "#3DDC97",
            "dirty": "#FFB547",
            "danger": "#FF6B7F",
            "ahead": "#5B9DFF",
            "decision": "#B79BFF",
            "agent": "#2DD4BF",
            "warning": "#FBBF24",
        },
        "heat": ("#102A5C", "#1D4FA3", "#2F7AE0", "#6DB0FF", "#BFF3F6"),
        "ramp": ("#1E40AF", "#2563EB", "#3B82F6", "#60A5FA", "#93C5FD"),
        "logo": ("#BAE6FD", "#7DD3FC", "#38BDF8", "#0EA5E9", "#0284C7"),
        "category": ("#4D94FF", "#6DD5DD", "#B79BFF", "#4FD1C5", "#7C9CFF", "#6C84B0"),
    },
    "contrast": {
        "label": "High Contrast (black/white, yellow focus)",
        "light": False,
        "palette": {
            "bg": "#000000",
            "surface": "#000000",
            "raised": "#000000",
            "border": "#FFFFFF",
            "border-focus": "#FFFF00",
            "text": "#FFFFFF",
            "muted": "#CCCCCC",
            "faint": "#999999",
            "primary": "#FFFFFF",
            "accent": "#FFFFFF",
            "ice": "#FFFFFF",
            "clean": "#FFFFFF",
            "dirty": "#FFFF00",
            "danger": "#FFFF00",
            "ahead": "#FFFFFF",
            "decision": "#FFFFFF",
            "agent": "#FFFFFF",
            "warning": "#FFFF00",
        },
        "heat": ("#333333", "#666666", "#999999", "#CCCCCC", "#FFFFFF"),
        "ramp": ("#666666", "#999999", "#CCCCCC", "#FFFFFF", "#FFFFFF"),
        "logo": ("#FFFFFF", "#CCCCCC", "#999999", "#666666", "#333333"),
        "category": ("#FFFFFF", "#CCCCCC", "#999999", "#FFFF00", "#666666", "#333333"),
    },
    "mono": {
        "label": "Monochrome (no colour)",
        "light": False,
        "palette": {
            "bg": "#000000",
            "surface": "#0A0A0A",
            "raised": "#141414",
            "border": "#676767",
            "border-focus": "#FFFFFF",
            "text": "#FFFFFF",
            "muted": "#C8C8C8",
            "faint": "#8A8A8A",
            "primary": "#FFFFFF",
            "accent": "#FFFFFF",
            "ice": "#FFFFFF",
            "clean": "#FFFFFF",
            "dirty": "#FFFFFF",
            "danger": "#FFFFFF",
            "ahead": "#FFFFFF",
            "decision": "#FFFFFF",
            "agent": "#FFFFFF",
            "warning": "#FFFFFF",
        },
        "heat": ("#1A1A1A", "#333333", "#4D4D4D", "#737373", "#B3B3B3"),
        "ramp": ("#4D4D4D", "#737373", "#9E9E9E", "#C8C8C8", "#FFFFFF"),
        "logo": ("#FFFFFF", "#C8C8C8", "#9E9E9E", "#737373", "#4D4D4D"),
        "category": ("#FFFFFF", "#C8C8C8", "#9E9E9E", "#737373", "#4D4D4D", "#333333"),
    },
}
DEFAULT_THEME = "midnight"

# Roles drawn as text; each must reach WCAG AA (4.5:1) against every background
# surface, except ``faint`` which is decoration-only and needs 3:1 (see the
# contrast test in tests/test_theme_contrast.py).
TEXT_ROLES = (
    "text",
    "muted",
    "faint",
    "primary",
    "accent",
    "ice",
    "clean",
    "dirty",
    "danger",
    "ahead",
    "decision",
    "agent",
    "warning",
)
BACKGROUNDS = ("bg", "surface", "raised")

PALETTE: dict[str, str] = {}
HEAT: list[str] = []
BLUE_RAMP: list[str] = []
LOGO_ROW_COLORS: list[str] = []
CATEGORY: list[str] = []
_active = DEFAULT_THEME


def no_color() -> bool:
    """True when the environment asks for no colour (``NO_COLOR`` or ``TERM=dumb``)."""
    return "NO_COLOR" in os.environ or os.environ.get("TERM", "") == "dumb"


def reduce_motion() -> bool:
    """True when animation should be skipped (``BREEZY_TRACE_REDUCE_MOTION``)."""
    return os.environ.get("BREEZY_TRACE_REDUCE_MOTION", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def apply_theme(name: str) -> str:
    """Make ``name`` the active theme (unknown names fall back to the default).

    ``NO_COLOR``/``TERM=dumb`` always resolve to ``mono`` regardless of ``name``.
    """
    global _active
    if name not in THEMES:
        name = DEFAULT_THEME
    if no_color():
        name = "mono"
    spec = THEMES[name]
    PALETTE.clear()
    PALETTE.update(spec["palette"])
    HEAT[:] = spec["heat"]
    BLUE_RAMP[:] = spec["ramp"]
    LOGO_ROW_COLORS[:] = spec["logo"]
    CATEGORY[:] = spec["category"]
    _active = name
    return name


def current_theme() -> str:
    return _active


def theme_label(name: str) -> str:
    return THEMES.get(name, THEMES[DEFAULT_THEME])["label"]


def is_light_theme(name: str | None = None) -> bool:
    return bool(THEMES.get(name or _active, THEMES[DEFAULT_THEME])["light"])


def next_theme(name: str) -> str:
    names = list(THEMES)
    return names[(names.index(name) + 1) % len(names)] if name in names else DEFAULT_THEME


def css_variables() -> dict[str, str]:
    """Active palette as Textual CSS variables (``$tr-bg``, ``$tr-primary``, ...)."""
    return {f"tr-{name}": value for name, value in PALETTE.items()}


def is_unavailable(status: GitStatus) -> bool:
    return status.branch == "unknown"


def changed_count(status: GitStatus) -> int:
    return status.staged + status.modified + status.untracked


def needs_attention(status: GitStatus) -> bool:
    if is_unavailable(status):
        return False
    return changed_count(status) > 0 or status.ahead > 0 or status.behind > 0


def state_color(status: GitStatus, palette: dict[str, str] | None = None) -> str:
    """Single colour summarising a repository, most urgent state first."""
    pal = PALETTE if palette is None else palette
    if is_unavailable(status):
        return pal["faint"]
    if status.behind > 0:
        return pal["danger"]
    if changed_count(status) > 0:
        return pal["dirty"]
    if status.ahead > 0:
        return pal["ahead"]
    return pal["clean"]


def state_segments(status: GitStatus) -> list[tuple[str, str]]:
    """Compact ``(text, colour)`` pieces such as ``±3 ↑2 ↓1`` or a check mark."""
    if is_unavailable(status):
        return [("?", PALETTE["faint"])]
    segments: list[tuple[str, str]] = []
    changed = changed_count(status)
    if changed:
        segments.append((f"{glyph('changed')}{changed}", PALETTE["dirty"]))
    if status.ahead:
        segments.append((f"{glyph('ahead')}{status.ahead}", PALETTE["ahead"]))
    if status.behind:
        segments.append((f"{glyph('behind')}{status.behind}", PALETTE["danger"]))
    return segments or [(glyph("clean"), PALETTE["clean"])]


def attention_reasons(status: GitStatus) -> list[str]:
    reasons: list[str] = []
    changed = changed_count(status)
    if changed:
        reasons.append(f"{changed} uncommitted")
    if status.ahead:
        reasons.append(f"{status.ahead} unpushed")
    if status.behind:
        reasons.append(f"{status.behind} behind")
    return reasons


def attention_rank(status: GitStatus) -> int:
    """Lower sorts first: behind, then dirty, then unpushed."""
    if status.behind > 0:
        return 0
    if changed_count(status) > 0:
        return 1
    return 2


apply_theme(DEFAULT_THEME)
