"""Render pipeline and chrome for the app shell (TraceRendering mixin)."""

import os
import sys
from contextlib import suppress

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text
from textual.app import App
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import DataTable, Static

from breezy_trace.ui.keymap import LOBBY_VIEWS
from breezy_trace.ui.text import _colorize, _segments_text
from breezy_trace.ui.theme import (
    PALETTE,
    is_light_theme,
    is_unavailable,
    needs_attention,
)
from breezy_trace.ui.views import ASYNC_VIEWS, VIEW_TITLES, WIDE_WIDTH
from breezy_trace.ui.widgets import TabLabel


class TraceRendering:
    """Top bar, view switching, async view loading and column layout."""

    def _refresh_topbar(self) -> None:
        assert self._main is not None
        bar_text = Text()
        bar_text.append("Breezy Trace", style=f"bold {PALETTE['primary']}")
        project = self.active_project
        if self.current_view in LOBBY_VIEWS or project is None:
            bar_text.append("  ·  by Breezy Labs", style=PALETTE["muted"])
            total = len(self.registry.list_projects())
            if total:
                attention = sum(needs_attention(status) for status in self._states.values())
                bar_text.append(
                    f"   {total} project{'s' if total != 1 else ''}", style=PALETTE["text"]
                )
                if attention:
                    bar_text.append(f"  ·  {attention} need attention", style=PALETTE["dirty"])
        else:
            bar_text.append("  ›  ", style=PALETTE["faint"])
            bar_text.append(project.name, style=f"bold {PALETTE['text']}")
            status = self._states.get(project.id)
            if status is not None and not is_unavailable(status):
                bar_text.append(f"   {status.branch}  ", style=PALETTE["muted"])
                bar_text.append_text(_segments_text(status))
        bar_text.append("   ? help", style=PALETTE["faint"])
        self._main.query_one("#topbar", Static).update(bar_text)

    def _render(self, view: str, body: RenderableType) -> None:
        assert self._main is not None
        lobby = view in LOBBY_VIEWS
        if view == "home":
            self._sync_project_table()
        self._view_seq += 1
        self.current_view = view
        self._main.query_one("#project-list").display = lobby
        self._main.query_one("#tabs").display = not lobby
        panel = self._main.query_one("#content-panel", VerticalScroll)
        panel.border_title = VIEW_TITLES.get(view, view.upper())
        self._main.query_one("#content", Static).update(
            _colorize(body) if isinstance(body, str) else body
        )
        self._sync_welcome_widgets(lobby and not self.registry.list_projects())
        for label in self._main.query(TabLabel):
            label.set_class(label.target_view == view, "active")
        self._refresh_topbar()
        panel.scroll_home(animate=False)
        if self.screen is self._main:
            if lobby:
                self._main.query_one("#project-table", DataTable).focus()
            else:
                panel.focus()

    def _sync_welcome_widgets(self, visible: bool) -> None:
        """Show the first-run buttons and old-console tip only in an empty lobby."""
        assert self._main is not None
        self._main.query_one("#welcome-actions", Horizontal).display = visible
        old_console = sys.platform == "win32" and not os.environ.get("WT_SESSION")
        # The PR #32 lobby hint explains an unregistered repository; do not stack a
        # second hint on top of it.
        hint_visible = (
            visible
            and old_console
            and self.unregistered_root is None
            and not self._terminal_hint_dismissed
        )
        self._main.query_one("#welcome-hint", Horizontal).display = hint_visible

    # ------------------------------------------------------------------- theme

    def _sync_builtin_theme(self) -> None:
        """Match Textual's own light/dark base so built-in widgets stay readable."""
        light = is_light_theme()
        if hasattr(App, "theme"):
            with suppress(Exception):  # an unknown theme name on an older Textual
                self.theme = "textual-light" if light else "textual-dark"
        elif hasattr(App, "dark"):
            with suppress(Exception):
                self.dark = not light

    # ------------------------------------------------------------------- views

    def _render_view(self, view: str) -> None:
        if view == "search":
            self._render("search", self._search_text())
            return
        if view == "home":
            self._close_active_visit()
            self._render("home", self._home())
            return
        project = self.active_project
        if project is None:
            self._close_active_visit()
            self._render("home", self._home())
            return
        self._ensure_visit(project)
        if view == "standup":
            self._render_async("standup", self._standup_text)
        elif view in ASYNC_VIEWS:
            builders = {
                "overview": self._overview,
                "git": self._git,
                "activity": self._activity_view,
                "code": self._code,
            }
            self._render_async(view, lambda: builders[view](project))
        else:
            renderers = {
                "metrics": self._metrics_view,
                "journal": self._journal,
                "settings": self._settings,
            }
            renderer = renderers.get(view)
            self._render(view, renderer(project) if renderer else "Unknown workspace view.")

    def _render_async(self, view: str, build) -> None:
        """Switch to ``view`` immediately and fill it in from a background thread, so a
        slow repository (thousands of changed files, a network drive) can never freeze
        the keyboard. Results for a view you have already left are dropped."""
        self._render(view, Text("Loading…", style=PALETTE["muted"]))
        ticket = self._view_seq
        self.run_worker(
            lambda: self._build_view(ticket, view, build),
            thread=True,
            group="views",
            exclusive=True,
            exit_on_error=False,
        )

    def _build_view(self, ticket: int, view: str, build) -> None:
        try:
            body = build()
        except Exception as error:  # noqa: BLE001
            body = Text(f"Could not load this view: {error}", style=PALETTE["danger"])
        try:
            self.call_from_thread(self._finish_view, ticket, view, body)
        except Exception:  # noqa: BLE001
            return  # the app is shutting down

    def _finish_view(self, ticket: int, view: str, body: RenderableType) -> None:
        if self._main is None or ticket != self._view_seq or self.current_view != view:
            return
        project = self.active_project
        if view == "overview" and project is not None:
            state = self._overview_state.pop(project.id, None)
            if state is not None:
                self._record_state(project.id, state[0], state[1])
        self._main.query_one("#content", Static).update(
            _colorize(body) if isinstance(body, str) else body
        )
        self._refresh_topbar()

    def _columns_renderable(self, view: str) -> RenderableType:
        """Two columns on wide terminals, one stacked column otherwise."""
        header, left, right = self._parts[view]
        if self._width < WIDE_WIDTH:
            stacked = Text()
            stacked.append_text(header)
            stacked.append_text(left)
            stacked.append("\n")
            stacked.append_text(right)
            return stacked
        grid = Table.grid(expand=True, padding=(0, 3))
        grid.add_column(ratio=1)
        grid.add_column(ratio=1)
        grid.add_row(left, right)
        return Group(header, grid)
