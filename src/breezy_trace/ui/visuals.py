"""Pure helpers for terminal charts and animation frames (no UI imports)."""

import math
from collections.abc import Sequence

from breezy_trace.ui.theme.glyphs import (
    SPARK_BASIC,
    SPARK_FULL,
    glyph,
    glyph_mode,
    spark_levels,
    spinner_frames,
)

CHECK = glyph("clean")
SPINNER = spinner_frames()
SPARK_LEVELS = spark_levels()
BASIC = glyph_mode() != "full"


def basic_glyphs() -> bool:
    """True when the active glyph set is not ``full`` (kept for CLI callers)."""
    return BASIC


def sparkline(values: Sequence[int], basic: bool | None = None) -> str:
    """One block character per value; zero is the lowest level, any activity is higher."""
    if not values:
        return ""
    levels = spark_levels() if basic is None else (SPARK_BASIC if basic else SPARK_FULL)
    peak = max(values)
    if peak <= 0:
        return levels[0] * len(values)
    top = len(levels) - 2
    return "".join(
        levels[0] if value <= 0 else levels[1 + round(value / peak * top)] for value in values
    )


def heat_level(value: int, peak: int) -> int:
    """Map a count onto 0-4; any non-zero count is at least level 1."""
    if value <= 0 or peak <= 0:
        return 0
    return max(1, min(4, math.ceil(4 * value / peak)))


def bar(value: int, peak: int, width: int) -> str:
    if value <= 0 or peak <= 0 or width <= 0:
        return ""
    return glyph("block") * max(1, round(width * value / peak))


_FONT = {
    "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "R": ("████ ", "█   █", "████ ", "█  █ ", "█   █"),
    "A": (" ███ ", "█   █", "█████", "█   █", "█   █"),
    "C": (" ████", "█    ", "█    ", "█    ", " ████"),
    "E": ("█████", "█    ", "████ ", "█    ", "█████"),
}
LOGO_ROWS: tuple[str, ...] = tuple(
    " ".join(_FONT[letter][row] for letter in "TRACE") for row in range(5)
)
LOGO_WIDTH = len(LOGO_ROWS[0])


def logo_frame(
    tick: int, start: int = 0, speed: int = 2, trail: int = 5
) -> list[list[tuple[str, str]]]:
    """Block-letter logo under a left-to-right scan.

    Each cell is ``(char, kind)``: ``hidden`` (not reached yet), ``flash`` (the scan
    head), ``trail`` (just behind it) or ``settled`` (final colour by row).
    """
    scan = (tick - start) * speed
    frame: list[list[tuple[str, str]]] = []
    for row in LOGO_ROWS:
        cells: list[tuple[str, str]] = []
        for x, char in enumerate(row):
            behind = scan - x
            if char == " " or behind < 0:
                cells.append((" ", "hidden"))
            elif behind <= 1:
                cells.append((char, "flash"))
            elif behind <= trail:
                cells.append((char, "trail"))
            else:
                cells.append((char, "settled"))
        frame.append(cells)
    return frame


def node_positions(width: int, nodes: int) -> list[int]:
    if nodes <= 1:
        return [width // 2]
    return sorted({round(index * (width - 1) / (nodes - 1)) for index in range(nodes)})


def trace_path(tick: int, width: int, nodes: int, ticks: int = 18) -> list[tuple[str, int]]:
    """A line that draws left to right with node glyphs; each cell is ``(char, node_index)``.

    ``node_index`` is -1 for line segments and blanks, so callers can colour each node
    (for example by the Git state of the project it stands for).
    """
    reach = round(width * min(max(tick, 0), ticks) / ticks)
    positions = node_positions(width, nodes)
    line = glyph("line_h")
    node = glyph("node")
    cells: list[tuple[str, int]] = []
    for x in range(width):
        if x >= reach:
            cells.append((" ", -1))
        elif x in positions:
            cells.append((node, positions.index(x)))
        else:
            cells.append((line, -1))
    return cells


def stacked_cells(values: Sequence[int], width: int) -> list[int]:
    """Split ``width`` cells across ``values`` proportionally (largest remainder)."""
    total = sum(values)
    if total <= 0 or width <= 0:
        return [0] * len(values)
    exact = [value * width / total for value in values]
    cells = [int(share) for share in exact]
    order = sorted(range(len(values)), key=lambda i: exact[i] - cells[i], reverse=True)
    for index in order[: width - sum(cells)]:
        cells[index] += 1
    return cells


def reveal_text(text: str, tick: int, start: int) -> str:
    """Letters of ``text`` revealed one per tick after ``start``."""
    return text[: max(0, min(len(text), tick - start))]


def wave_frame(
    width: int,
    height: int,
    tick: int,
    ramp: Sequence[str],
    speed: float = 1.0,
) -> list[list[tuple[str, str]]]:
    """One frame of top-down pixel waves for the splash backdrop.

    Each row is a depth slice — top rows are deep water, bottom rows the
    shallows — and drifting sine bands place ``~``/``≈`` crests coloured from
    ``ramp`` (index 0 = deepest, last = lightest). ``speed`` scales the drift.
    Returns ``height`` rows of ``(char, color)`` cells for the caller to style.
    """
    if width <= 0 or height <= 0 or not ramp:
        return []
    last = len(ramp) - 1
    rows: list[list[tuple[str, str]]] = []
    for y in range(height):
        depth = y / max(1, height - 1)
        phase = tick * 0.11 * speed + y * 0.45
        cells: list[tuple[str, str]] = []
        for x in range(width):
            v = (
                math.sin(x * 0.21 + phase)
                + 0.55 * math.sin(x * 0.47 - phase * 1.31 + y * 0.7)
                + 0.3 * math.sin(x * 0.09 - tick * 0.05 * speed)
            ) / 1.85
            if v > 0.8:
                char = "≈"
            elif v > 0.62:
                char = "~"
            elif v > 0.45 and depth > 0.3:
                char = "·"
            else:
                char = " "
            shade = int((v + 1.0) * 0.5 * last) + (1 if depth > 0.75 else 0)
            cells.append((char, ramp[max(0, min(last, shade))]))
        rows.append(cells)
    return rows
