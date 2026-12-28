"""Named glyphs with ``full`` / ``basic`` / ``ascii`` fallbacks.

``BREEZY_TRACE_GLYPHS`` selects the set: ``full`` (default), ``basic`` (fonts that
lack thin blocks and braille, e.g. classic Windows consoles) or ``ascii`` (no box
drawing or symbols at all, for the oldest consoles and screen readers). ``TERM=dumb``
also selects ``ascii``.
"""

import os
import sys

GLYPHS: dict[str, dict[str, str]] = {
    # Git-state glyphs; the word next to them always carries the meaning too.
    "clean": {"full": "✓", "basic": "√", "ascii": "+"},
    "dirty": {"full": "!", "basic": "!", "ascii": "!"},
    "ahead": {"full": "↑", "basic": "^", "ascii": "^"},
    "behind": {"full": "↓", "basic": "v", "ascii": "v"},
    "unknown": {"full": "?", "basic": "?", "ascii": "?"},
    # Trace-line motif and list markers.
    "node": {"full": "●", "basic": "•", "ascii": "o"},
    "node_open": {"full": "○", "basic": "o", "ascii": "o"},
    "line_h": {"full": "─", "basic": "-", "ascii": "-"},
    "line_v": {"full": "│", "basic": "|", "ascii": "|"},
    "decision": {"full": "◆", "basic": "o", "ascii": "o"},
    "changed": {"full": "±", "basic": "±", "ascii": "+"},
    "bullet": {"full": "•", "basic": "•", "ascii": "-"},
    "block": {"full": "█", "basic": "█", "ascii": "#"},
    # Project map: boxes, edge elbows and the selection marker.
    "corner_tl": {"full": "╭", "basic": ".", "ascii": "+"},
    "corner_tr": {"full": "╮", "basic": ".", "ascii": "+"},
    "corner_bl": {"full": "╰", "basic": "'", "ascii": "+"},
    "corner_br": {"full": "╯", "basic": "'", "ascii": "+"},
    "tee_r": {"full": "├", "basic": "+", "ascii": "+"},
    "tee_l": {"full": "┤", "basic": "+", "ascii": "+"},
    "tee_d": {"full": "┬", "basic": "+", "ascii": "+"},
    "tee_u": {"full": "┴", "basic": "+", "ascii": "+"},
    "cross": {"full": "┼", "basic": "+", "ascii": "+"},
    "arrow_l": {"full": "◀", "basic": "<", "ascii": "<"},
    "arrow_r": {"full": "▶", "basic": ">", "ascii": ">"},
    "sel": {"full": "▶", "basic": ">", "ascii": ">"},
}

SPARK_FULL = "▁▂▃▄▅▆▇█"
SPARK_BASIC = "·░▒▓█"
SPARK_ASCII = " .:-=+*#%@"

SPINNER_FULL = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
SPINNER_BASIC = "|/-\\"


def glyph_mode() -> str:
    mode = os.environ.get("BREEZY_TRACE_GLYPHS", "").strip().lower()
    if mode in {"full", "basic", "ascii"}:
        return mode
    if os.environ.get("TERM", "") == "dumb":
        return "ascii"
    # The classic Windows console (Consolas) draws thin blocks and braille as empty
    # boxes; Windows Terminal does not.
    if sys.platform == "win32" and not os.environ.get("WT_SESSION"):
        return "basic"
    return "full"


def glyph(name: str) -> str:
    """The active-set glyph for ``name``; unknown names raise ``KeyError``."""
    return GLYPHS[name][glyph_mode()]


def spark_levels() -> str:
    return {"full": SPARK_FULL, "basic": SPARK_BASIC, "ascii": SPARK_ASCII}[glyph_mode()]


def spinner_frames() -> str:
    return SPINNER_FULL if glyph_mode() == "full" else SPINNER_BASIC
