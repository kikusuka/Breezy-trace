"""The connect screen: wire an AI assistant to Breezy Trace from inside the app."""

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets._option_list import Option

from breezy_trace.services import connect as connect_service
from breezy_trace.ui import copy as ui_copy


class ConnectScreen(ModalScreen[None]):
    """Lists detected AI clients; Enter wires the highlighted one."""

    CSS = """
    ConnectScreen { align: center middle; background: $tr-bg 70%; }
    #connect-dialog {
        width: 88; max-width: 94%; height: auto; max-height: 90%;
        border: round $tr-primary; background: $tr-surface; padding: 1 2;
        border-title-color: $tr-primary; border-title-style: bold;
    }
    #connect-list { height: auto; max-height: 16; }
    #connect-result { height: auto; color: $tr-muted; margin-top: 1; }
    #connect-foot { height: auto; color: $tr-faint; margin-top: 1; }
    """
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "close", "Close"),
        Binding("q", "close", "Close", show=False),
        Binding("w", "toggle_writes", "Writes"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._writes = False
        self._statuses = connect_service.list_clients()

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="connect-dialog"):
            options = OptionList(id="connect-list")
            for status in self._statuses:
                options.add_option(Option(self._label(status), id=status.spec.id))
            yield options
            yield Static("", id="connect-result", markup=False)
            yield Static("", id="connect-foot", markup=False)

    @staticmethod
    def _label(status: connect_service.ClientStatus) -> str:
        state = (
            "connected" if status.configured else ("installed" if status.installed else "not found")
        )
        return f"{status.spec.name} — {state} · {status.spec.blurb}"

    def on_mount(self) -> None:
        self.query_one("#connect-dialog").border_title = ui_copy.CONNECT_TITLE
        option_list = self.query_one("#connect-list", OptionList)
        option_list.focus()
        option_list.action_first()
        self._refresh_foot()

    def _refresh_foot(self) -> None:
        template = ui_copy.CONNECT_WRITES_ON if self._writes else ui_copy.CONNECT_WRITES_OFF
        self.query_one("#connect-foot", Static).update(template)

    def action_toggle_writes(self) -> None:
        self._writes = not self._writes
        self._refresh_foot()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        option = event.option
        if option is None:
            return
        status = next((s for s in self._statuses if s.spec.id == option.id), None)
        if status is None:
            return
        if status.spec.kind != "claude-code" and not status.installed:
            self._say(ui_copy.CONNECT_UNAVAILABLE.format(name=status.spec.name))
            return
        result = self.query_one("#connect-result", Static)
        result.update(ui_copy.CONNECT_RUNNING.format(name=status.spec.name))
        client_id = status.spec.id
        writes = self._writes

        def run() -> None:
            try:
                lines = connect_service.connect_client(client_id, allow_writes=writes, scope="user")
            except connect_service.ConnectError as error:
                self.app.call_from_thread(
                    self._say, ui_copy.CONNECT_FAILED.format(name=client_id, error=error)
                )
                return
            self.app.call_from_thread(self._connected, client_id, status.spec.name, lines)

        self.run_worker(run, thread=True)

    def _connected(self, client_id: str, name: str, lines: list[str]) -> None:
        detail = "\n".join(f"  {line}" for line in lines)
        self._say(f"{ui_copy.CONNECT_DONE.format(name=name)}\n{detail}")
        self._statuses = connect_service.list_clients()
        option_list = self.query_one("#connect-list", OptionList)
        option_list.clear_options()
        for status in self._statuses:
            option_list.add_option(Option(self._label(status), id=status.spec.id))
        self.notify(f"{name} connected.", title="Connect")

    def _say(self, text: str) -> None:
        self.query_one("#connect-result", Static).update(text)

    def action_close(self) -> None:
        self.dismiss(None)
