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

TICK_SECONDS = 0.04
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
        layers: ocean content;
        align: center middle;
        background: $tr-bg;
    }
    #intro-waves {
        layer: ocean;
        width: 100%;
        height: 100%;
    }
    #intro-art {
        layer: content;
        width: 56;
        height: auto;
        background: transparent;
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
        yield Static(id="intro-art", markup=False)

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

    def _render_ocean(self, tick: int) -> Text:
        """Render a full-screen top-down aerial ocean wave field."""
        w = max(24, self.size.width)
        h = max(8, self.size.height)
        ramp = self._ramp
        last = len(ramp) - 1
        glyphs = (" ", "·", "∼", "~", "≈", "≋")
        t = tick * 0.16
        out = Text()
        for y in range(h):
            if y:
                out.append("\n")
            # Perspective: gently tighter ripples near the horizon, broader swells below
            yf = y * (0.28 + 0.12 * (y / max(1, h - 1)))
            for x in range(w):
                xf = x * 0.14
                swell = (
                    math.sin(xf + yf * 1.15 - t)
                    + 0.6 * math.sin(xf * 0.6 - yf * 0.8 + t * 0.7)
                    + 0.4 * math.sin((xf + yf) * 1.7 + t * 1.1)
                )
                norm = (swell + 2.0) / 4.0
                idx = min(len(glyphs) - 1, max(0, int(norm * len(glyphs))))
                ch = glyphs[idx]
                if ch == " ":
                    out.append(" ")
                else:
                    col = ramp[min(last, max(0, int(norm * len(ramp))))]
                    out.append(ch, style=col)
        return out

    def _draw(self) -> bool:
        """Render the current frame; return whether every project has reported in."""
        tick = self._tick
        width = min(ART_WIDTH, max(24, self.size.width - 4))
        splash = current_theme() in SPLASH_THEMES
        pal = SPLASH_PALETTE if splash else PALETTE
        self._pal = pal
        self._logo_cols = SPLASH_LOGO if splash else LOGO_ROW_COLORS
        self._ramp = SPLASH_RAMP if splash else BLUE_RAMP

        total, loaded, attention, colors = self.app.boot_status(palette=pal if splash else None)
        ready = total == 0 or loaded >= total

        self.query_one("#intro-waves", Static).update(self._render_ocean(tick))
        art = self.query_one("#intro-art", Static)
        art.styles.width = width
        lines: list[Text] = [
            Text(
                _centered(reveal_text(KICKER, tick, 0), width),
                style=f"bold {pal['muted']}",
            )
        ]
        lines.extend(self._logo_lines(tick, width))
        lines.append(Text())
        lines.append(self._path_line(tick, width, total, colors))
        lines.append(Text())
        lines.extend(self._log_lines(tick, width, total, loaded, attention, ready))
        lines.append(Text())
        lines.append(Text(_centered(ui_copy.INTRO_SKIP, width), style=pal["faint"]))
        art.update(Text("\n").join(lines))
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
