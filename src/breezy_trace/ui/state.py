"""Background Git-state loading for the project list (TraceState mixin)."""

from datetime import date
from pathlib import Path

from rich.text import Text
from textual.widgets import DataTable
from textual.widgets.data_table import CellDoesNotExist, RowDoesNotExist

from breezy_trace.core.models import GitStatus
from breezy_trace.core.series import bucket_days, rebucket
from breezy_trace.services.git import commit_activity, inspect_status
from breezy_trace.ui.text import _segments_text
from breezy_trace.ui.theme import PALETTE, needs_attention, state_color
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import HISTORY_DAYS
from breezy_trace.ui.visuals import sparkline


class TraceState:
    """Loads each project's Git status and 84-day commit history off-thread."""

    def _start_state_load(self, projects: list) -> None:
        if not projects:
            return
        self.run_worker(
            lambda: self._load_states(projects),
            thread=True,
            group="project-states",
            exit_on_error=False,
        )

    def _load_states(self, projects: list) -> None:
        """Thread worker: read-only Git status and commit history, applied as each lands."""
        for project in projects:
            path = Path(project.path)
            try:
                status = inspect_status(path)
            except Exception:  # noqa: BLE001
                status = GitStatus.unavailable("Status unavailable.")
            try:
                daily = bucket_days(commit_activity(path, HISTORY_DAYS), HISTORY_DAYS, date.today())
            except Exception:  # noqa: BLE001
                daily = [0] * HISTORY_DAYS
            try:
                self.call_from_thread(self._apply_state, project.id, status, daily)
            except Exception:  # noqa: BLE001
                return  # the app is shutting down

    def _record_state(
        self, project_id: str, status: GitStatus, daily: list[int] | None = None
    ) -> None:
        assert self._main is not None
        self._states[project_id] = status
        if daily is not None:
            self._history[project_id] = daily
        table = self._main.query_one("#project-table", DataTable)
        try:
            table.update_cell(
                project_id,
                "state",
                Text(glyph("node"), style=state_color(status)),
                update_width=False,
            )
            table.update_cell(project_id, "delta", _segments_text(status), update_width=False)
            history = self._history.get(project_id)
            if history is not None:
                table.update_cell(
                    project_id,
                    "spark",
                    Text(sparkline(rebucket(history[-30:], 3)), style=PALETTE["primary"]),
                    update_width=False,
                )
        except (CellDoesNotExist, RowDoesNotExist):
            return

    def _apply_state(
        self, project_id: str, status: GitStatus, daily: list[int] | None = None
    ) -> None:
        self._record_state(project_id, status, daily)
        if self.current_view == "home":
            self._render_view("home")
        else:
            self._refresh_topbar()

    def boot_status(self) -> tuple[int, int, int, list[str | None]]:
        """For the intro: (projects, loaded, needing attention, per-project state colours)."""
        ids = self._boot_ids
        loaded = [item for item in ids if item in self._states]
        attention = sum(needs_attention(self._states[item]) for item in loaded)
        colors = [state_color(self._states[item]) if item in self._states else None for item in ids]
        return len(ids), len(loaded), attention, colors
