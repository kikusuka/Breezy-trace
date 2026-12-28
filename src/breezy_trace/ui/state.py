"""Background Git-state loading and the project table (TraceState mixin)."""

from contextlib import suppress
from datetime import date
from pathlib import Path

from rich.text import Text
from textual.widgets import DataTable
from textual.widgets.data_table import CellDoesNotExist, RowDoesNotExist

from breezy_trace.core.lobby import STATE_TTL_SECONDS, LobbyItem, build_lobby
from breezy_trace.core.models import GitStatus, Project
from breezy_trace.core.series import bucket_days, rebucket
from breezy_trace.services.git import commit_activity, inspect_status
from breezy_trace.services.lobby import left_off_summaries
from breezy_trace.ui.text import _segments_text
from breezy_trace.ui.theme import PALETTE, attention_rank, needs_attention, state_color
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import HISTORY_DAYS
from breezy_trace.ui.visuals import sparkline


class TraceState:
    """Loads each project's Git status and 84-day commit history off-thread.

    Cache-first: ``_states``/``_history``/``_state_loaded_at`` persist for the
    app's lifetime, the lobby renders from them instantly, and the worker only
    re-checks entries older than ``STATE_TTL_SECONDS`` (or all of them after
    ``r``). The home view re-renders once when a batch lands, not per project.
    """

    def _start_state_load(self, projects: list[Project], force: bool = False) -> None:
        if not projects:
            return
        if not force:
            now = self._now()
            projects = [
                project
                for project in projects
                if project.id not in self._states
                or self._state_loaded_at.get(project.id) is None
                or (now - self._state_loaded_at[project.id]).total_seconds() > STATE_TTL_SECONDS
            ]
            if not projects:
                return
        self.run_worker(
            lambda: self._load_states(projects),
            thread=True,
            group="project-states",
            exit_on_error=False,
        )

    def _load_states(self, projects: list[Project]) -> None:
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
        try:
            self.call_from_thread(self._states_loaded)
        except Exception:  # noqa: BLE001
            return  # the app is shutting down

    def _record_state(
        self, project_id: str, status: GitStatus, daily: list[int] | None = None
    ) -> None:
        assert self._main is not None
        self._states[project_id] = status
        if daily is not None:
            self._history[project_id] = daily
            self._state_loaded_at[project_id] = self._now()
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
        """One project's fresh Git data landed: update cells and the top bar."""
        self._record_state(project_id, status, daily)
        self._refresh_topbar()

    def _states_loaded(self) -> None:
        """A state-load batch finished: repaint the lobby once with everything fresh."""
        if self.current_view == "home":
            self._render_view("home")
        else:
            self._refresh_topbar()

    # ------------------------------------------------------------- lobby rows

    def _lobby_items(self) -> list[LobbyItem]:
        """Sortable facts for every registered project (Git facts from the cache)."""
        projects = self.registry.list_projects()
        left_off = left_off_summaries(self.registry.db_path)
        items: list[LobbyItem] = []
        for project in projects:
            status = self._states.get(project.id)
            left = left_off.get(project.id)
            items.append(
                LobbyItem(
                    project_id=project.id,
                    name=project.name,
                    last_seen=(
                        (left.last_seen if left is not None else None)
                        or project.last_opened_at
                        or project.registered_at
                    ),
                    registered_at=project.registered_at,
                    attention=needs_attention(status) if status is not None else False,
                    attention_rank=attention_rank(status) if status is not None else 0,
                )
            )
        return items

    def _sync_project_table(self) -> None:
        """Rebuild the project table in the current sort/filter order.

        Rows are filled straight from the ``_states``/``_history`` cache, so the
        table is complete on first paint and stays live as background Git work
        lands in ``_record_state``.
        """
        assert self._main is not None
        table = self._main.query_one("#project-table", DataTable)
        projects = {project.id: project for project in self.registry.list_projects()}
        ordered = build_lobby(self._lobby_items(), self._lobby_sort, self._lobby_filter)
        cursor_key: str | None = None
        if table.row_count:
            with suppress(Exception):
                cursor_key = table.ordered_rows[table.cursor_coordinate[0]].key.value
        table.clear()
        for item in ordered:
            project = projects[item.project_id]
            status = self._states.get(project.id)
            history = self._history.get(project.id)
            if status is not None:
                state_cell = Text(glyph("node"), style=state_color(status))
                delta_cell = _segments_text(status)
            else:
                state_cell = Text(glyph("node_open"), style=PALETTE["faint"])
                delta_cell = Text("…", style=PALETTE["faint"])
            spark_cell = (
                Text(sparkline(rebucket(history[-30:], 3)), style=PALETTE["primary"])
                if history is not None
                else Text("")
            )
            table.add_row(state_cell, project.name, delta_cell, spark_cell, key=project.id)
        indices = {item.project_id: position for position, item in enumerate(ordered)}
        if cursor_key in indices:
            table.move_cursor(row=indices[cursor_key])
        elif table.row_count:
            table.move_cursor(row=0)
        self._main.query_one(
            "#project-list"
        ).border_title = f"PROJECTS · {self._lobby_sort} · {self._lobby_filter}"

    def boot_status(
        self, palette: dict[str, str] | None = None
    ) -> tuple[int, int, int, list[str | None]]:
        """For the intro: (projects, loaded, needing attention, per-project state colours)."""
        ids = self._boot_ids
        loaded = [item for item in ids if item in self._states]
        attention = sum(needs_attention(self._states[item]) for item in loaded)
        colors = [
            state_color(self._states[item], palette) if item in self._states else None
            for item in ids
        ]
        return len(ids), len(loaded), attention, colors
