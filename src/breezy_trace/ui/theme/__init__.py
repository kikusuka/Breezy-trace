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
    "abyss": {
        "label": "Deep Abyss (near-black navy)",
        "light": False,
        "palette": {
            "bg": "#020617",
            "surface": "#0B1526",
            "raised": "#14213D",
            "border": "#5E7CA8",
            "border-focus": "#7DD3FC",
            "text": "#E8F0FF",
            "muted": "#A3BCE4",
            "faint": "#6E84B0",
            "primary": "#8AB8FF",
            "accent": "#D8F3F8",
            "ice": "#8FD8E8",
            "clean": "#3DDC97",
            "dirty": "#FFB547",
            "danger": "#FF6B7F",
            "ahead": "#8AB8FF",
            "decision": "#B79BFF",
            "agent": "#2DD4BF",
            "warning": "#FBBF24",
        },
        "heat": ("#0A1E3F", "#123A6B", "#1D5AA8", "#6FA8FF", "#D8F3F8"),
        "ramp": ("#1E3A8A", "#2563EB", "#3B82F6", "#7AA8FF", "#BFDBFE"),
        "logo": ("#E0F2FE", "#BAE6FD", "#7DD3FC", "#38BDF8", "#0369A1"),
        "category": ("#8AB8FF", "#9ADCF0", "#C4B5FD", "#5EEAD4", "#FCD34D", "#93C5FD"),
    },
    "cobalt": {
        "label": "Cobalt (vivid blue)",
        "light": False,
        "palette": {
            "bg": "#0A1D5E",
            "surface": "#102A85",
            "raised": "#16309A",
            "border": "#9DBBFF",
            "border-focus": "#EAF0FF",
            "text": "#F2F6FF",
            "muted": "#C2D2F7",
            "faint": "#8CA3D4",
            "primary": "#ADC6FF",
            "accent": "#EAF4FF",
            "ice": "#9ADCF0",
            "clean": "#3DDC97",
            "dirty": "#FFB547",
            "danger": "#FF9AA8",
            "ahead": "#ADC6FF",
            "decision": "#B79BFF",
            "agent": "#2DD4BF",
            "warning": "#FBBF24",
        },
        "heat": ("#102A85", "#1A3FB8", "#2B5CE0", "#8FB0FF", "#EAF4FF"),
        "ramp": ("#1D4ED8", "#3B82F6", "#60A5FA", "#93C5FD", "#DBEAFE"),
        "logo": ("#DBEAFE", "#BFDBFE", "#93C5FD", "#60A5FA", "#3B82F6"),
        "category": ("#ADC6FF", "#9ADCF0", "#C4B5FD", "#67E8F9", "#FCD34D", "#93C5FD"),
    },
    "marina": {
        "label": "Marina (steel blue)",
        "light": False,
        "palette": {
            "bg": "#071A33",
            "surface": "#0E2A52",
            "raised": "#173A6E",
            "border": "#6488B8",
            "border-focus": "#67D8E8",
            "text": "#E4EEFF",
            "muted": "#9AB4DA",
            "faint": "#748DB4",
            "primary": "#6FA8FF",
            "accent": "#C9F2F8",
            "ice": "#7FD4E6",
            "clean": "#3DDC97",
            "dirty": "#FFB547",
            "danger": "#FF9AA8",
            "ahead": "#6FA8FF",
            "decision": "#B79BFF",
            "agent": "#2DD4BF",
            "warning": "#FBBF24",
        },
        "heat": ("#0E2A52", "#17457F", "#1F5FA8", "#6FA8FF", "#C9F2F8"),
        "ramp": ("#1E40AF", "#2563EB", "#3B82F6", "#60A5FA", "#93C5FD"),
        "logo": ("#E0F2FE", "#BAE6FD", "#60A5FA", "#3B82F6", "#1D4ED8"),
        "category": ("#6FA8FF", "#7FD4E6", "#C4B5FD", "#5EEAD4", "#FCD34D", "#93C5FD"),
    },
    "pelagic": {
        "label": "Pelagic (deep sea)",
        "light": False,
        "palette": {
            "bg": "#03222F",
            "surface": "#0A3145",
            "raised": "#10455E",
            "border": "#6FB7CC",
            "border-focus": "#BAE6FD",
            "text": "#E8F7FC",
            "muted": "#A9CFDC",
            "faint": "#6E97A6",
            "primary": "#7DD3FC",
            "accent": "#A5F3FC",
            "ice": "#67E8F9",
            "clean": "#3DDC97",
            "dirty": "#FFB547",
            "danger": "#FF9AA8",
            "ahead": "#7DD3FC",
            "decision": "#C4B5FD",
            "agent": "#2DD4BF",
            "warning": "#FBBF24",
        },
        "heat": ("#0A3145", "#124B63", "#1B6E85", "#4FB3D9", "#BAE6FD"),
        "ramp": ("#0E7490", "#0891B2", "#22D3EE", "#67E8F9", "#E0F7FF"),
        "logo": ("#BAE6FD", "#7DD3FC", "#22D3EE", "#0891B2", "#0E7490"),
        "category": ("#7DD3FC", "#67E8F9", "#C4B5FD", "#5EEAD4", "#FCD34D", "#8FB7C9"),
    },
    "glacier": {
        "label": "Glacier (ice blue light)",
        "light": True,
        "palette": {
            "bg": "#E0EAFF",
            "surface": "#C9D9FF",
            "raised": "#C0D4FC",
            "border": "#1E40AF",
            "border-focus": "#0B1E3F",
            "text": "#0B1E3F",
            "muted": "#33477A",
            "faint": "#4E6390",
            "primary": "#1E3A8A",
            "accent": "#075985",
            "ice": "#0A3554",
            "clean": "#14532D",
            "dirty": "#92400E",
            "danger": "#991B1B",
            "ahead": "#1E3A8A",
            "decision": "#5B21B6",
            "agent": "#115E59",
            "warning": "#854D0E",
        },
        "heat": ("#DBEAFE", "#BFDBFE", "#93C5FD", "#60A5FA", "#1D4ED8"),
        "ramp": ("#93C5FD", "#60A5FA", "#3B82F6", "#2563EB", "#1D4ED8"),
        "logo": ("#0B1E3F", "#1E3A8A", "#1D4ED8", "#3B82F6", "#60A5FA"),
        "category": ("#1D4ED8", "#0891B2", "#7C3AED", "#0D9488", "#DB2777", "#475569"),
    },
    "powder": {
        "label": "Powder (periwinkle light)",
        "light": True,
        "palette": {
            "bg": "#ECEFFE",
            "surface": "#DEE3FF",
            "raised": "#D0D7FC",
            "border": "#4338CA",
            "border-focus": "#312E81",
            "text": "#1E1B4B",
            "muted": "#3B3A6E",
            "faint": "#56548C",
            "primary": "#3730A3",
            "accent": "#1D4ED8",
            "ice": "#312E81",
            "clean": "#14532D",
            "dirty": "#92400E",
            "danger": "#991B1B",
            "ahead": "#3730A3",
            "decision": "#5B21B6",
            "agent": "#115E59",
            "warning": "#854D0E",
        },
        "heat": ("#E0E7FF", "#C7D2FE", "#A5B4FC", "#818CF8", "#4338CA"),
        "ramp": ("#A5B4FC", "#818CF8", "#6366F1", "#4F46E5", "#4338CA"),
        "logo": ("#1E1B4B", "#3730A3", "#4338CA", "#6366F1", "#818CF8"),
        "category": ("#4338CA", "#0891B2", "#7C3AED", "#0D9488", "#DB2777", "#64748B"),
    },
    "lagoon": {
        "label": "Lagoon (seafoam light)",
        "light": True,
        "palette": {
            "bg": "#E4F6F1",
            "surface": "#CFEDE5",
            "raised": "#BFE3D9",
            "border": "#0E7490",
            "border-focus": "#134E4A",
            "text": "#0A2E33",
            "muted": "#33555C",
            "faint": "#5C7B80",
            "primary": "#115E59",
            "accent": "#075985",
            "ice": "#155E75",
            "clean": "#166534",
            "dirty": "#92400E",
            "danger": "#991B1B",
            "ahead": "#115E59",
            "decision": "#6D28D9",
            "agent": "#115E59",
            "warning": "#854D0E",
        },
        "heat": ("#E4F6F1", "#C2E8DE", "#8FD0C2", "#2E8B7A", "#0F766E"),
        "ramp": ("#5EEAD4", "#2DD4BF", "#14B8A6", "#0D9488", "#115E59"),
        "logo": ("#0A2E33", "#0F766E", "#0E7490", "#155E75", "#14B8A6"),
        "category": ("#0E7490", "#6D28D9", "#0D9488", "#DB2777", "#EA580C", "#475569"),
    },
    "surf": {
        "label": "Surf (bright sea light)",
        "light": True,
        "palette": {
            "bg": "#D8F1FC",
            "surface": "#BEE7F8",
            "raised": "#A9DDF3",
            "border": "#0369A1",
            "border-focus": "#0C4A6E",
            "text": "#0A2A3F",
            "muted": "#33506B",
            "faint": "#55708C",
            "primary": "#075985",
            "accent": "#075985",
            "ice": "#0C4A6E",
            "clean": "#14532D",
            "dirty": "#92400E",
            "danger": "#991B1B",
            "ahead": "#075985",
            "decision": "#5B21B6",
            "agent": "#115E59",
            "warning": "#854D0E",
        },
        "heat": ("#E0F6FE", "#BAE6FD", "#7DD3FC", "#38BDF8", "#0369A1"),
        "ramp": ("#7DD3FC", "#38BDF8", "#0EA5E9", "#0284C7", "#075985"),
        "logo": ("#0A2A3F", "#075985", "#0369A1", "#0284C7", "#38BDF8"),
        "category": ("#0369A1", "#7C3AED", "#0D9488", "#DB2777", "#EA580C", "#475569"),
    },
    "slate": {
        "label": "Slate (neutral dark)",
        "light": False,
        "palette": {
            "bg": "#0F1117",
            "surface": "#161A23",
            "raised": "#1E2430",
            "border": "#68758F",
            "border-focus": "#93B4F5",
            "text": "#E6EAF2",
            "muted": "#A3AEC2",
            "faint": "#7B879E",
            "primary": "#8FB4F8",
            "accent": "#C6D8FA",
            "ice": "#9CC8E8",
            "clean": "#6BD49A",
            "dirty": "#E8B86D",
            "danger": "#F08A92",
            "ahead": "#8FB4F8",
            "decision": "#C4A8F0",
            "agent": "#68C7BE",
            "warning": "#E8C56D",
        },
        "heat": ("#1A2130", "#263652", "#34507D", "#5E86C7", "#A8C7FA"),
        "ramp": ("#4B628A", "#5E7DB0", "#769BD6", "#93B4F5", "#C6D8FA"),
        "logo": ("#E6EAF2", "#C6D8FA", "#93B4F5", "#6B8EC9", "#4B628A"),
        "category": ("#8FB4F8", "#9CC8E8", "#C4A8F0", "#68C7BE", "#E8B86D", "#A3AEC2"),
    },
    "aurora": {
        "label": "Aurora (obsidian teal)",
        "light": False,
        "palette": {
            "bg": "#0B1316",
            "surface": "#111D21",
            "raised": "#18282E",
            "border": "#4F757D",
            "border-focus": "#7ED6C9",
            "text": "#E4F0F0",
            "muted": "#9BB5B8",
            "faint": "#738F94",
            "primary": "#7ED6C9",
            "accent": "#BFECE4",
            "ice": "#8ACDE0",
            "clean": "#6FD49B",
            "dirty": "#E8B96F",
            "danger": "#F08E96",
            "ahead": "#8ACDE0",
            "decision": "#BEA9F2",
            "agent": "#7ED6C9",
            "warning": "#E8C670",
        },
        "heat": ("#15282D", "#1E4047", "#2B5E66", "#4B969A", "#9CE0D5"),
        "ramp": ("#2B5E66", "#3B7E85", "#51A1A6", "#7ED6C9", "#BFECE4"),
        "logo": ("#E4F0F0", "#BFECE4", "#7ED6C9", "#4B969A", "#2B5E66"),
        "category": ("#7ED6C9", "#8ACDE0", "#BEA9F2", "#6FD49B", "#E8B96F", "#9BB5B8"),
    },
    "paper": {
        "label": "Paper (warm editorial light)",
        "light": True,
        "palette": {
            "bg": "#F7F5F0",
            "surface": "#EFECE5",
            "raised": "#E4E0D7",
            "border": "#6F6A60",
            "border-focus": "#2B4C7E",
            "text": "#1F1E1A",
            "muted": "#4F4B42",
            "faint": "#6B665B",
            "primary": "#244675",
            "accent": "#1B3B66",
            "ice": "#1F5669",
            "clean": "#1E5F38",
            "dirty": "#8A4A0B",
            "danger": "#9B2226",
            "ahead": "#244675",
            "decision": "#5B328A",
            "agent": "#145952",
            "warning": "#7A5207",
        },
        "heat": ("#E9E5DC", "#D5D0C3", "#A9BDD4", "#5C83B0", "#244675"),
        "ramp": ("#8AA3C4", "#6685AD", "#466894", "#2F517D", "#1B3B66"),
        "logo": ("#1F1E1A", "#244675", "#466894", "#6685AD", "#8AA3C4"),
        "category": ("#244675", "#5B328A", "#145952", "#9B2226", "#8A4A0B", "#4F4B42"),
    },
    "pine": {
        "label": "Pine (calm forest dark)",
        "light": False,
        "palette": {
            "bg": "#0F1612",
            "surface": "#16201A",
            "raised": "#1E2B23",
            "border": "#62806C",
            "border-focus": "#9FD4A8",
            "text": "#E6EFE8",
            "muted": "#A2B5A7",
            "faint": "#768C7D",
            "primary": "#93CE9E",
            "accent": "#C9E8CF",
            "ice": "#8DC9C2",
            "clean": "#7CD497",
            "dirty": "#E6BC73",
            "danger": "#EE8C90",
            "ahead": "#8DC9C2",
            "decision": "#C2AFE8",
            "agent": "#82C9BA",
            "warning": "#E6C773",
        },
        "heat": ("#1B2B21", "#284231", "#3A6146", "#5D966E", "#A7DAB1"),
        "ramp": ("#3A6146", "#4D7D5C", "#689E78", "#93CE9E", "#C9E8CF"),
        "logo": ("#E6EFE8", "#C9E8CF", "#93CE9E", "#5D966E", "#3A6146"),
        "category": ("#93CE9E", "#8DC9C2", "#C2AFE8", "#E6BC73", "#EE8C90", "#A2B5A7"),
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
