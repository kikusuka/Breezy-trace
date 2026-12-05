"""Small widgets shared by the app shell: tab labels and the folder picker."""

from pathlib import Path
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Static

from breezy_trace.services import actions
from breezy_trace.ui import copy as ui_copy


class TabLabel(Static):
    """One-row clickable tab; the keyboard (1-7, Esc) is the primary way to switch."""

    def __init__(self, view: str, label: str) -> None:
        super().__init__(label, id=f"tab-{view}", markup=False)
        self.target_view = view

    def on_click(self) -> None:
        self.app.action_goto(self.target_view)


class ProjectPicker(ModalScreen[Path | None]):
    """Terminal-native folder picker for opening a Git project."""

    CSS = """
    ProjectPicker { align: center middle; background: $tr-bg 80%; }
    #picker-dialog { width: 86%; height: 86%; border: round $tr-primary; background: $tr-surface; padding: 1 2; }
    #picker-title { color: $tr-primary; text-style: bold; height: auto; }
    #picker-hint { color: $tr-muted; height: auto; }
    #folder-path { margin: 1 0; }
    #directory-tree { height: 1fr; border: round $tr-border; background: $tr-surface; }
    #picker-actions { height: 3; align: right middle; }
    #picker-actions Button { margin-left: 1; }
    """
    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, initial_path: Path | None = None) -> None:
        super().__init__()
        self.initial_path = initial_path

    def compose(self) -> ComposeResult:
        start = self.initial_path or Path.home()
        with Vertical(id="picker-dialog"):
            yield Static(ui_copy.OPEN_PROJECT_TITLE, id="picker-title")
            yield Static(
                ui_copy.OPEN_PROJECT_HINT,
                id="picker-hint",
            )
            yield Input(
                value=str(start), placeholder=ui_copy.OPEN_PROJECT_PLACEHOLDER, id="folder-path"
            )
            yield DirectoryTree(str(start), id="directory-tree")
            with Horizontal(id="picker-actions"):
                yield Button(ui_copy.OPEN_PATH, id="open-path", variant="primary")
                yield Button(ui_copy.USE_SELECTED_FOLDER, id="open-selected")
                yield Button(ui_copy.CANCEL, id="cancel-picker")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel-picker":
            self.dismiss(None)
            return
        if event.button.id == "open-path":
            value = self.query_one("#folder-path", Input).value.strip()
            if value:
                self.dismiss(Path(actions.clean_path_text(value)).expanduser())
            return
        if event.button.id == "open-selected":
            node = self.query_one("#directory-tree", DirectoryTree).cursor_node
            if node is not None and node.data is not None:
                self.dismiss(Path(node.data.path))
