"""Boot sequence.

A scan sweeps the TRACE logo into place, a line draws beneath it with one node per
project (each node takes its project's Git-state colour as the data arrives), and a
short boot log reports what was really loaded. Any key or click skips it.

It doubles as the loading screen: it ends once the animation has played and every
project has reported in, with a hard cap so a slow repository can never hold it up.
"""

import math

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Static

from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.theme import BLUE_RAMP, LOGO_ROW_COLORS, PALETTE, current_theme
from breezy_trace.ui.visuals import (
    CHECK,
    LOGO_WIDTH,
    SPINNER,
    logo_frame,
    reveal_text,
    trace_path,
)

KICKER = ui_copy.INTRO_KICKER
SMALL_TITLE = ui_copy.INTRO_SMALL_TITLE

TICK_SECONDS = 0.08
LOGO_START = 6
PATH_START = 14
LOG_STARTS = (20, 26)
ATTENTION_START = 32
HOLD_TICKS = 14
MIN_TICKS = 46
MAX_TICKS = 90
ART_WIDTH = 56
LOG_WIDTH = 36
MAX_NODES = 9

# The intro is the brand moment: on the blue-family themes it plays on a fixed
# Breezy-blue backdrop with its own azure ramp, regardless of the app theme.
# ``contrast`` and ``mono`` keep their own colours (high-contrast and
# achromatic promises apply here too).
SPLASH_THEMES = {"sky", "midnight"}
SPLASH_BG = "#1D3A86"
SPLASH_PALETTE = {
    "text": "#F0F7FF",
    "muted": "#D6E4FA",
    "faint": "#B7C9EC",
    "primary": "#BFDBFE",
    "clean": "#6EE7B7",
    "dirty": "#FCD34D",
    "danger": "#FDA4AF",
    "ahead": "#93C5FD",
    "ice": "#BAE6FD",
}
SPLASH_LOGO = ("#F0F9FF", "#E0F2FE", "#BAE6FD", "#7DD3FC", "#38BDF8")
SPLASH_RAMP = ("#60A5FA", "#7DD3FC", "#93C5FD", "#BAE6FD", "#E0F2FE")


def _centered(text: str, width: int) -> str:
    return " " * max(0, (width - len(text)) // 2) + text


class IntroScreen(Screen[None]):
    """Full-screen welcome that doubles as the loading screen."""

    CSS = """
    IntroScreen {
        align: center middle;
        background: $tr-bg;
    }
    #intro-waves {
        width: 100%;
        height: 100%;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._tick = 0
        self._done = False
        self._ready_tick: int | None = None
        self._timer = None
        self._pal = PALETTE
        self._logo_cols = LOGO_ROW_COLORS
        self._ramp = BLUE_RAMP

    def compose(self) -> ComposeResult:
        yield Static(id="intro-waves", markup=False)

    def on_mount(self) -> None:
        if current_theme() in SPLASH_THEMES:
            self.styles.background = SPLASH_BG
        self._draw()
        self._timer = self.set_interval(TICK_SECONDS, self._advance)

    def _advance(self) -> None:
        self._tick += 1
        ready = self._draw()
        if ready and self._ready_tick is None:
            self._ready_tick = self._tick
        if self._tick >= MAX_TICKS:
            self._finish()
        elif ready and self._tick >= MIN_TICKS:
            shown = max(self._ready_tick or 0, ATTENTION_START)
            if self._tick >= shown + HOLD_TICKS:
                self._finish()

    # ------------------------------------------------------------------ drawing

    def _logo_lines(self, tick: int, width: int) -> list[Text]:
        pal = self._pal
        if width < LOGO_WIDTH:
            return [
                Text(
                    _centered(reveal_text(SMALL_TITLE, tick, LOGO_START), width),
                    style=f"bold {pal['ice']}",
                )
            ]
        pad = " " * ((width - LOGO_WIDTH) // 2)
        kind_styles = {
            "flash": f"bold {pal['text']}",
            "trail": f"bold {pal['ice']}",
        }
        lines: list[Text] = []
        for row_index, row in enumerate(logo_frame(tick, start=LOGO_START)):
            line = Text(pad)
            for char, kind in row:
                style = kind_styles.get(kind) or f"bold {self._logo_cols[row_index]}"
                line.append(char, style=style)
            lines.append(line)
        return lines

    def _path_line(self, tick: int, width: int, total: int, colors: list[str | None]) -> Text:
        line = Text()
        if tick < PATH_START:
            return line
        nodes = max(2, min(total, MAX_NODES)) if total else 3
        cells = trace_path(tick - PATH_START, width, nodes)
        last = len(self._ramp) - 1
        for x, (char, node) in enumerate(cells):
            if node >= 0:
                color = colors[node] if node < len(colors) and colors[node] else self._pal["ice"]
                line.append(char, style=f"bold {color}")
            else:
                line.append(char, style=self._ramp[min(last, x * len(self._ramp) // max(1, width))])
        return line

    def _log_lines(
        self, tick: int, width: int, total: int, loaded: int, attention: int, ready: bool
    ) -> list[Text]:
        pad = " " * max(0, (width - LOG_WIDTH) // 2)
        pal = self._pal
        lines: list[Text] = []

        def entry(icon: str, color: str, label: str, value: str, value_color: str) -> Text:
            line = Text(pad)
            line.append(f"{icon} ", style=f"bold {color}")
            line.append(f"{label:<11}", style=pal["muted"])
            line.append(value, style=value_color)
            return line

        if tick >= LOG_STARTS[0]:
            value = "empty" if total == 0 else f"{total} project{'s' if total != 1 else ''}"
            lines.append(entry(CHECK, pal["clean"], ui_copy.INTRO_REGISTRY, value, pal["text"]))
        else:
            lines.append(Text())
        if tick >= LOG_STARTS[1] and total:
            if ready:
                lines.append(
                    entry(
                        CHECK,
                        pal["clean"],
                        ui_copy.INTRO_GIT_STATE,
                        f"{total}/{total}",
                        pal["text"],
                    )
                )
            else:
                lines.append(
                    entry(
                        SPINNER[tick % len(SPINNER)],
                        pal["primary"],
                        ui_copy.INTRO_GIT_STATE,
                        f"{loaded}/{total}",
                        pal["muted"],
                    )
                )
        else:
            lines.append(Text())
        if tick >= ATTENTION_START and ready:
            if total == 0:
                lines.append(
                    entry(
                        "›",
                        pal["primary"],
                        ui_copy.INTRO_NEXT,
                        ui_copy.INTRO_ADD_REPOSITORY,
                        pal["text"],
                    )
                )
            elif attention:
                lines.append(
                    entry(
                        "!",
                        pal["dirty"],
                        ui_copy.INTRO_ATTENTION,
                        f"{attention} need attention",
                        pal["dirty"],
                    )
                )
            else:
                lines.append(
                    entry(
                        CHECK,
                        pal["clean"],
                        ui_copy.INTRO_ATTENTION,
                        ui_copy.INTRO_ALL_CLEAN,
                        pal["clean"],
                    )
                )
        else:
            lines.append(Text())
        return lines

    def _render_ocean_row(
        self,
        y: int,
        w: int,
        h: int,
        t: float,
        overlay: Text | None = None,
        offset_x: int = 0,
    ) -> Text:
        """Render one fast run-length-styled row of top-down ocean waves.

        When ``overlay`` is provided, its non-space characters replace the ocean
        cells directly so text floats over the water with no plain box behind it.
        """
        ramp = self._ramp
        last = len(ramp) - 1
        glyphs = (" ", "·", "∼", "~", "≈", "≋")
        ng = len(glyphs)
        nr = len(ramp)
        yf = y * (0.28 + 0.12 * (y / max(1, h - 1)))
        sin = math.sin

        ov_chars: list[tuple[str, str]] | None = None
        if overlay is not None:
            plain = overlay.plain
            ov_styles = [""] * len(plain)
            for span in overlay.spans:
                st = str(span.style) if span.style else ""
                for i in range(max(0, span.start), min(len(plain), span.end)):
                    ov_styles[i] = st
            ov_chars = list(zip(plain, ov_styles, strict=True))

        out = Text()
        run_chars: list[str] = []
        run_style: str | None = None
        for x in range(w):
            ov_idx = x - offset_x
            if ov_chars is not None and 0 <= ov_idx < len(ov_chars) and ov_chars[ov_idx][0] != " ":
                ch, style = ov_chars[ov_idx]
            else:
                xf = x * 0.14
                swell = (
                    sin(xf + yf * 1.15 - t)
                    + 0.6 * sin(xf * 0.6 - yf * 0.8 + t * 0.7)
                    + 0.4 * sin((xf + yf) * 1.7 + t * 1.1)
                )
                norm = (swell + 2.0) * 0.25
                idx = int(norm * ng)
                if idx <= 0:
                    ch, style = " ", ""
                else:
                    if idx >= ng:
                        idx = ng - 1
                    ch = glyphs[idx]
                    ridx = int(norm * nr)
                    style = ramp[ridx if ridx <= last else last]
            if style == run_style:
                run_chars.append(ch)
            else:
                if run_chars:
                    out.append("".join(run_chars), style=run_style or None)
                run_chars = [ch]
                run_style = style
        if run_chars:
            out.append("".join(run_chars), style=run_style or None)
        return out

    def _draw(self) -> bool:
        """Render the current frame; return whether every project has reported in."""
        tick = self._tick
        full_w = max(24, self.size.width)
        full_h = max(12, self.size.height)
        width = min(ART_WIDTH, max(24, full_w - 4))
        splash = current_theme() in SPLASH_THEMES
        pal = SPLASH_PALETTE if splash else PALETTE
        self._pal = pal
        self._logo_cols = SPLASH_LOGO if splash else LOGO_ROW_COLORS
        self._ramp = SPLASH_RAMP if splash else BLUE_RAMP

        total, loaded, attention, colors = self.app.boot_status(palette=pal if splash else None)
        ready = total == 0 or loaded >= total

        fg: list[Text] = [
            Text(
                _centered(reveal_text(KICKER, tick, 0), width),
                style=f"bold {pal['muted']}",
            )
        ]
        fg.extend(self._logo_lines(tick, width))
        fg.append(Text())
        fg.append(self._path_line(tick, width, total, colors))
        fg.append(Text())
        fg.extend(self._log_lines(tick, width, total, loaded, attention, ready))
        fg.append(Text())
        fg.append(Text(_centered(ui_copy.INTRO_SKIP, width), style=pal["faint"]))

        t = tick * 0.22
        top = max(0, (full_h - len(fg)) // 2)
        offset_x = max(0, (full_w - width) // 2)
        rows: list[Text] = []
        for y in range(full_h):
            fg_idx = y - top
            overlay = fg[fg_idx] if 0 <= fg_idx < len(fg) and fg[fg_idx].plain.strip() else None
            rows.append(self._render_ocean_row(y, full_w, full_h, t, overlay, offset_x))

        self.query_one("#intro-waves", Static).update(Text("\n").join(rows))
        return ready

    # ------------------------------------------------------------------ control

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        if self._timer is not None:
            self._timer.stop()
        # dismiss() (not pop_screen) so the push_screen result callback runs —
        # the app uses it to offer the first-run tour after the intro.
        self.dismiss()

    def on_key(self, event: events.Key) -> None:
        event.stop()
        self._finish()

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self._finish()
