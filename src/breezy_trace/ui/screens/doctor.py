"""The health-check screen: runs ``services.doctor`` off the UI thread."""

from typing import ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from breezy_trace.services import doctor
from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.theme import PALETTE


def _status_style(status: str) -> str:
    key = {"ok": "clean", "warn": "dirty", "fail": "danger"}.get(status, "muted")
    return PALETTE[key]


class DoctorScreen(ModalScreen[None]):
    """Runs the doctor checks in a worker, then shows the report."""

    CSS = """
    DoctorScreen { align: center middle; background: $tr-bg 70%; }
    #doctor-dialog {
        width: 84; max-width: 94%; height: auto; max-height: 90%;
        border: round $tr-primary; background: $tr-surface; padding: 1 2;
        border-title-color: $tr-primary; border-title-style: bold;
        scrollbar-size-vertical: 1;
    }
    #doctor-body { height: auto; }
    #doctor-foot { height: auto; color: $tr-faint; margin-top: 1; }
    """
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "close", "Close"),
        Binding("q", "close", "Close", show=False),
    ]

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="doctor-dialog"):
            yield Static(ui_copy.DOCTOR_RUNNING, id="doctor-body", markup=False)
            yield Static("", id="doctor-foot", markup=False)

    def on_mount(self) -> None:
        self.query_one("#doctor-dialog").border_title = ui_copy.DOCTOR_TITLE
        registry = self.app.registry

        def run() -> None:
            checks = doctor.run_doctor(registry)
            self.app.call_from_thread(self._show_results, checks)

        self.run_worker(run, thread=True)

    def _show_results(self, checks: list[doctor.Check]) -> None:
        body = Text()
        for check in checks:
            body.append(f"{check.status.upper():<5}  ", style=_status_style(check.status))
            body.append(f"{check.name:<12} ", style=f"bold {PALETTE['text']}")
            body.append(f"{check.detail}\n", style=PALETTE["muted"])
        self.query_one("#doctor-body", Static).update(body)
        failures = sum(1 for check in checks if check.status == "fail")
        warnings = sum(1 for check in checks if check.status == "warn")
        if failures:
            foot = ui_copy.DOCTOR_FOOT_FAIL.format(failures=failures)
        elif warnings:
            foot = ui_copy.DOCTOR_FOOT_WARN.format(warnings=warnings)
        else:
            foot = ui_copy.DOCTOR_FOOT_OK
        self.query_one("#doctor-foot", Static).update(foot)

    def action_close(self) -> None:
        self.dismiss(None)
