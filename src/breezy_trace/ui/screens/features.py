"""The feature browser: every capability, including the ones with no key."""

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.features import build_features_text


class FeaturesScreen(ModalScreen[None]):
    """Scrollable catalogue of everything Breezy Trace can do."""

    CSS = """
    FeaturesScreen { align: center middle; background: $tr-bg 70%; }
    #features-dialog {
        width: 96%; max-width: 110; height: 92%;
        border: round $tr-primary; background: $tr-surface; padding: 0 2;
        border-title-color: $tr-primary; border-title-style: bold;
        scrollbar-size-vertical: 1;
    }
    #features-foot { height: 1; padding: 0 2; background: $tr-surface; color: $tr-faint; }
    """
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "close", "Close"),
        Binding("question_mark", "close", "Close", show=False),
        Binding("q", "close", "Close", show=False),
    ]

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="features-dialog"):
            yield Static(build_features_text(), id="features-body")
        yield Static(ui_copy.HELP_FOOTER, id="features-foot", markup=False)

    def on_mount(self) -> None:
        self.query_one("#features-dialog").border_title = ui_copy.FEATURES_TITLE

    def action_close(self) -> None:
        self.dismiss(None)
