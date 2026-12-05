"""Shared Rich-Text building blocks for every screen."""

from rich.cells import cell_len
from rich.text import Text

from breezy_trace.core.models import GitStatus
from breezy_trace.ui.theme import PALETTE, state_segments
from breezy_trace.ui.theme.glyphs import glyph

MUTED_PREFIXES = (
    "Run:",
    "CLI:",
    "Commands:",
    "Metadata only",
    "Capture context",
    "Local symbol",
    "Recorded Git",
    "Remote branch",
    "Scanning is",
    "Supported discovery",
    "Refresh metadata",
    "Create a portable",
    "Restore explicitly",
    "Inspect this",
    "Other editor",
    "Claude Code and OpenCode metadata",
    "Keys:",
    "Key:",
    "Press ?",
    "Theme:",
)


def _clean(value: str) -> str:
    """Drop control characters so stored text cannot disturb the terminal."""
    return "".join(ch for ch in value if ch.isprintable() or ch in "\n\t")


def fit(text: str, width: int) -> str:
    """Truncate ``text`` to ``width`` terminal cells with an ellipsis, then pad.

    Width is measured in display cells (``rich.cells.cell_len``) so CJK, emoji and
    combining characters never break column alignment.
    """
    text = _clean(text)
    if width <= 0:
        return ""
    if cell_len(text) > width:
        keep = width - 1
        out: list[str] = []
        used = 0
        for ch in text:
            w = cell_len(ch)
            if used + w > keep:
                break
            out.append(ch)
            used += w
        text = "".join(out).rstrip() + "…"
    return text + " " * max(0, width - cell_len(text))


def _heading(out: Text, title: str, note: str = "") -> None:
    if out.plain:
        out.append("\n")
    out.append(title.upper(), style=f"bold {PALETTE['primary']}")
    if note:
        out.append(f"  {note}", style=PALETTE["muted"])
    out.append("\n")


def _kv(out: Text, label: str, value: str, color: str | None = None, width: int = 14) -> None:
    out.append(fit(label, width), style=PALETTE["muted"])
    out.append(f"{value}\n", style=color or PALETTE["text"])


def _human_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _segments_text(status: GitStatus) -> Text:
    text = Text()
    for index, (piece, color) in enumerate(state_segments(status)):
        if index:
            text.append(" ")
        text.append(piece, style=color)
    return text


def _colorize(body: str) -> Text:
    """Give plain section/line text the palette: headings, muted hints, body."""
    out = Text()
    for index, line in enumerate(body.split("\n")):
        if index:
            out.append("\n")
        stripped = line.strip()
        is_heading = (
            bool(stripped)
            and not line.startswith((" ", glyph("bullet"), glyph("node_open")))
            and any(ch.isalpha() for ch in stripped)
            and stripped == stripped.upper()
        )
        if is_heading:
            out.append(_clean(line), style=f"bold {PALETTE['primary']}")
        elif stripped.startswith(MUTED_PREFIXES):
            out.append(_clean(line), style=PALETTE["muted"])
        else:
            out.append(_clean(line))
    return out
