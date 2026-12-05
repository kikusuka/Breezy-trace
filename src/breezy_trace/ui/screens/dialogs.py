"""Dialogs: data-entry form, task chooser and the universal help screen."""

from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.theme import PALETTE, current_theme, theme_label

DIALOG_CSS = """
#form-dialog, #choice-dialog {
    width: 72; max-width: 94%; height: auto; max-height: 90%;
    border: round $tr-primary; background: $tr-surface; padding: 1 2;
}
#form-title, #choice-title { color: $tr-primary; text-style: bold; height: auto; }
.form-label { color: $tr-muted; height: 1; margin-top: 1; }
#form-hint { color: $tr-faint; height: auto; margin-top: 1; }
#form-actions { height: 3; margin-top: 1; align: right middle; }
#form-actions Button { margin-left: 1; }
#choice-list { height: auto; max-height: 14; margin-top: 1; background: $tr-surface; border: round $tr-border; }
"""


class FormScreen(ModalScreen["dict[str, str] | None"]):
    """A small form. Enter moves to the next field and saves on the last one."""

    CSS = "FormScreen { align: center middle; background: $tr-bg 70%; }" + DIALOG_CSS
    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        hint: str = "",
        required: tuple[str, ...] | None = None,
        defaults: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._title = title
        self._fields = fields
        self._hint = hint
        self._required = required if required is not None else (fields[0][0],)
        self._defaults = defaults or {}

    def compose(self) -> ComposeResult:
        with Vertical(id="form-dialog"):
            yield Static(self._title, id="form-title", markup=False)
            for key, label, placeholder in self._fields:
                yield Static(label, classes="form-label", markup=False)
                yield Input(
                    value=self._defaults.get(key, ""), placeholder=placeholder, id=f"field-{key}"
                )
            if self._hint:
                yield Static(self._hint, id="form-hint", markup=False)
            with Horizontal(id="form-actions"):
                yield Button(ui_copy.SAVE, id="form-save", variant="primary")
                yield Button(ui_copy.CANCEL, id="form-cancel")

    def on_mount(self) -> None:
        self.query(Input).first().focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        inputs = list(self.query(Input))
        index = inputs.index(event.input)
        if index < len(inputs) - 1:
            inputs[index + 1].focus()
        else:
            self._save()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "form-cancel":
            self.dismiss(None)
        else:
            self._save()

    def _save(self) -> None:
        values = {
            key: self.query_one(f"#field-{key}", Input).value.strip()
            for key, _label, _placeholder in self._fields
        }
        for key, label, _placeholder in self._fields:
            if key in self._required and not values[key]:
                self.app.notify(ui_copy.REQUIRED_FIELD.format(label=label), severity="warning")
                self.query_one(f"#field-{key}", Input).focus()
                return
        self.dismiss(values)


class ConfirmScreen(ModalScreen[bool]):
    """Yes/no question for anything destructive. Cancel is focused first, so Enter is safe."""

    CSS = """
    ConfirmScreen { align: center middle; background: $tr-bg 70%; }
    #confirm-dialog {
        width: 74; max-width: 94%; height: auto; max-height: 90%;
        border: round $tr-danger; background: $tr-surface; padding: 1 2;
    }
    #confirm-title { color: $tr-danger; text-style: bold; height: auto; margin-bottom: 1; }
    #confirm-body { height: auto; }
    #confirm-actions { height: 3; margin-top: 1; align: right middle; }
    #confirm-actions Button { margin-left: 1; }
    """
    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, lines: list[str], confirm_label: str = "Remove") -> None:
        super().__init__()
        self._title = title
        self._lines = lines
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Static(self._title, id="confirm-title", markup=False)
            yield Static(Text("\n".join(self._lines)), id="confirm-body")
            with Horizontal(id="confirm-actions"):
                yield Button(self._confirm_label, id="confirm-yes", variant="error")
                yield Button(ui_copy.CANCEL, id="confirm-no", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#confirm-no", Button).focus()

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")


class ChoiceScreen(ModalScreen["str | None"]):
    """Pick one item from a short list; returns the chosen id."""

    CSS = "ChoiceScreen { align: center middle; background: $tr-bg 70%; }" + DIALOG_CSS
    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, options: list[tuple[str, str]]) -> None:
        super().__init__()
        self._title = title
        self._options = options

    def compose(self) -> ComposeResult:
        with Vertical(id="choice-dialog"):
            yield Static(self._title, id="choice-title", markup=False)
            yield OptionList(
                *[Option(Text(label), id=option_id) for option_id, label in self._options],
                id="choice-list",
            )
            yield Static(ui_copy.CHOOSE_OR_CANCEL, id="form-hint", markup=False)

    def on_mount(self) -> None:
        self.query_one("#choice-list", OptionList).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)


def build_help_text() -> Text:
    out = Text()
    out.append(ui_copy.APP_TITLE, style=f"bold {PALETTE['primary']}")
    out.append(f"  ·  {ui_copy.APP_TAGLINE}\n", style=PALETTE["muted"])
    out.append(f"{ui_copy.PRIVACY_PROMISE}\n", style=PALETTE["muted"])
    for title, rows in ui_copy.HELP_KEYS:
        out.append(f"\n{title.upper()}\n", style=f"bold {PALETTE['primary']}")
        width = max(len(key) for key, _ in rows) + 2
        for key, meaning in rows:
            out.append(f"{key:<{width}}", style=f"bold {PALETTE['ice']}")
            out.append(f"{meaning}\n", style=PALETTE["text"])
    out.append("\nTHEME\n", style=f"bold {PALETTE['primary']}")
    out.append(f"{theme_label(current_theme())}", style=PALETTE["text"])
    out.append("   (T or F2 to switch; remembered next time)\n", style=PALETTE["muted"])
    return out


class HelpScreen(ModalScreen[None]):
    """Universal help: every key, every manual feature, and how to read the screen."""

    CSS = """
    HelpScreen { align: center middle; background: $tr-bg 70%; }
    #help-dialog {
        width: 96%; max-width: 110; height: 92%;
        border: round $tr-primary; background: $tr-surface; padding: 0 2;
        border-title-color: $tr-primary; border-title-style: bold;
        scrollbar-size-vertical: 1;
    }
    #help-foot { height: 1; padding: 0 2; background: $tr-surface; color: $tr-faint; }
    """
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "close", "Close"),
        Binding("question_mark", "close", "Close", show=False),
        Binding("q", "close", "Close", show=False),
    ]

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help-dialog"):
            yield Static(build_help_text(), id="help-body")
        yield Static(ui_copy.HELP_FOOTER, id="help-foot", markup=False)

    def on_mount(self) -> None:
        self.query_one("#help-dialog").border_title = "HELP"

    def action_close(self) -> None:
        self.dismiss(None)
