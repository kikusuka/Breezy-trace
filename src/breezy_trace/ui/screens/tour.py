"""The first-run tour: five short steps over the lobby and a project page."""

from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.theme import PALETTE

TOUR_CSS = """
TourScreen { align: center middle; background: $tr-bg 70%; }
#tour-dialog {
    width: 84; max-width: 94%; height: auto; max-height: 90%;
    border: round $tr-primary; background: $tr-surface; padding: 1 2;
    border-title-color: $tr-primary; border-title-style: bold;
}
#tour-step { color: $tr-primary; text-style: bold; height: auto; margin-bottom: 1; }
#tour-body { height: auto; color: $tr-text; }
#tour-progress { height: 1; margin-top: 1; color: $tr-faint; }
#tour-actions { height: 3; margin-top: 1; align: right middle; }
#tour-actions Button { margin-left: 1; }
"""


class TourScreen(ModalScreen[None]):
    """Guided walkthrough. Any exit — finish, skip or Escape — ends the tour."""

    CSS = TOUR_CSS
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "done", "Done"),
        Binding("q", "done", "Done", show=False),
        Binding("right", "next", "Next", show=False),
        Binding("enter", "next", "Next", show=False),
        Binding("space", "next", "Next", show=False),
        Binding("left", "back", "Back", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._index = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="tour-dialog"):
            yield Static("", id="tour-step", markup=False)
            yield Static("", id="tour-body")
            yield Static("", id="tour-progress", markup=False)
            with Horizontal(id="tour-actions"):
                yield Button("Back", id="tour-back")
                yield Button("Next", id="tour-next", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#tour-dialog", Vertical).border_title = ui_copy.TOUR_TITLE
        self._show()

    # ------------------------------------------------------------- rendering

    def _show(self) -> None:
        title, lines = ui_copy.TOUR_STEPS[self._index]
        self.query_one("#tour-step", Static).update(Text(title, style=f"bold {PALETTE['primary']}"))
        body = Text("\n".join(lines))
        self.query_one("#tour-body", Static).update(body)
        total = len(ui_copy.TOUR_STEPS)
        self.query_one("#tour-progress", Static).update(
            f"Step {self._index + 1} of {total} · → next · ← back · Esc done"
        )
        self.query_one("#tour-back", Button).display = self._index > 0
        next_button = self.query_one("#tour-next", Button)
        next_button.label = "Done" if self._index == total - 1 else "Next"

    # --------------------------------------------------------------- actions

    def action_next(self) -> None:
        if self._index < len(ui_copy.TOUR_STEPS) - 1:
            self._index += 1
            self._show()
        else:
            self.action_done()

    def action_back(self) -> None:
        if self._index > 0:
            self._index -= 1
            self._show()

    def action_done(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "tour-back":
            self.action_back()
        elif self._index == len(ui_copy.TOUR_STEPS) - 1:
            self.action_done()
        else:
            self.action_next()
