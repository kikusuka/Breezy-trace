"""Project map screen: clustered, layered view of the code index (M38).

A thin shell around ``ui.mapview``: the screen owns state (zoom, focus,
selection, filter, inspector) and repaints the pure renderer. Data assembly
(``services.codemap.build_map``) runs in a worker with latest-request-wins
semantics so a rebuild never blocks the UI thread.

Zoom model: ``clusters`` shows directory clusters; ``Enter`` on a cluster
drills into ``files`` for that cluster; ``Esc``/``Backspace`` zooms back out
and finally closes. ``/`` filters node labels, ``i`` toggles the inspector,
``r`` rebuilds from the index.
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import events, on
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Input, Static

from breezy_trace.core.map import MapModel, MapNode, SymbolModel
from breezy_trace.core.models import Project
from breezy_trace.services import launchers
from breezy_trace.services.codemap import build_map, build_symbol_view
from breezy_trace.ui.mapview import (
    MapVM,
    build_map_vm,
    build_symbol_vm,
    node_at,
    render_map_text,
    render_mindmap_text,
    spatial_move,
)
from breezy_trace.ui.theme import PALETTE

_FOOTER = (
    "hjkl move · Enter zoom · v view · Esc back · / filter · i inspector · "
    "m matrix · e editor · r rebuild"
)


class MapScreen(Screen[None]):
    """Full-screen project map; needs ~60x20, scrolls when smaller."""

    CSS = """
    MapScreen { background: $tr-bg; }
    #map-header {
        height: 1; padding: 0 1; color: $tr-faint;
        background: $tr-surface;
    }
    #map-body { height: 1fr; }
    #map-canvas {
        width: 1fr; height: 1fr; padding: 0 1;
        color: $tr-text; background: $tr-bg;
    }
    #map-inspector {
        width: 34; height: 1fr; padding: 0 1;
        color: $tr-muted; background: $tr-surface;
        border-left: solid $tr-border;
        display: none;
    }
    #map-inspector.on { display: block; }
    /* Below 100 columns the side inspector becomes a bottom sheet. */
    MapScreen.narrow #map-body { layout: vertical; }
    MapScreen.narrow #map-inspector {
        width: 1fr; height: 10; border-left: none;
        border-top: solid $tr-border;
    }
    #map-filter {
        dock: bottom; height: 1; margin: 0 1;
        display: none;
    }
    #map-filter.on { display: block; }
    #map-matrix {
        dock: bottom; height: 14; padding: 0 1;
        color: $tr-muted; background: $tr-surface;
        border-top: solid $tr-border;
        display: none;
    }
    #map-matrix.on { display: block; }
    #map-footer {
        height: 1; padding: 0 1; color: $tr-faint;
        background: $tr-surface;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("h", "move('l')", "Left", show=False),
        Binding("left", "move('l')", "Left", show=False),
        Binding("l", "move('r')", "Right", show=False),
        Binding("right", "move('r')", "Right", show=False),
        Binding("j", "move('j')", "Down", show=False),
        Binding("down", "move('j')", "Down", show=False),
        Binding("k", "move('k')", "Up", show=False),
        Binding("up", "move('k')", "Up", show=False),
        Binding("enter", "zoom", "Zoom", show=False),
        Binding("escape", "back", "Back", show=False),
        Binding("backspace", "back", "Back", show=False),
        Binding("slash", "filter", "Filter", show=False),
        Binding("i", "inspector", "Inspector", show=False),
        Binding("m", "matrix", "Matrix", show=False),
        Binding("v", "toggle_view", "View", show=False),
        Binding("e", "editor", "Editor", show=False),
        Binding("r", "rebuild", "Rebuild", show=False),
        Binding("q", "close", "Close", show=False),
    ]

    def __init__(self, project: Project, db_path) -> None:
        super().__init__()
        self.project = project
        self.db_path = db_path
        self._model: MapModel | None = None
        self._mode = "clusters"
        self._focus: str | None = None
        self._expanded: str | None = None
        self._selected = 0
        self._inspector = True
        self._request = 0
        self._filter = ""
        self._error: str | None = None
        self._symbol_model: SymbolModel | None = None
        self._symbol_request = 0
        self._matrix = False
        self._mindmap = True

    def compose(self):
        yield Static("", id="map-header")
        with Horizontal(id="map-body"):
            with VerticalScroll():
                yield Static("", id="map-canvas")
            yield Static("", id="map-inspector")
        yield Static("", id="map-matrix")
        yield Input(placeholder="filter nodes…", id="map-filter")
        yield Static(_FOOTER, id="map-footer")

    MIN_WIDTH = 60
    MIN_HEIGHT = 20
    NARROW_WIDTH = 100

    def on_mount(self) -> None:
        self._apply_size_class()
        self._load()

    def on_resize(self) -> None:
        self._apply_size_class()
        self._repaint()

    def _apply_size_class(self) -> None:
        self.set_class(self.size.width < self.NARROW_WIDTH, "narrow")

    # ------------------------------------------------------------- data

    def _load(self) -> None:
        self._request += 1
        token = self._request
        project, db_path = self.project, self.db_path

        def work() -> None:
            try:
                result: MapModel | Exception = build_map(db_path, project)
            except Exception as error:  # noqa: BLE001 - surface, never crash
                result = error
            try:
                self.app.call_from_thread(self._apply_model, token, result)
            except Exception:  # noqa: BLE001 - screen may be gone
                return

        self.run_worker(work, thread=True, group="map", exit_on_error=False)

    def _apply_model(self, token: int, result: MapModel | Exception) -> None:
        if token != self._request:
            return  # a newer request superseded this one
        if isinstance(result, Exception):
            self._model = None
            self._error = str(result)
        else:
            self._model = result
            self._error = None
        self._repaint()

    def _load_symbols(self, path: str) -> None:
        self._symbol_request += 1
        token = self._symbol_request
        project, db_path = self.project, self.db_path

        def work() -> None:
            try:
                result: SymbolModel | Exception = build_symbol_view(db_path, project, path)
            except Exception as error:  # noqa: BLE001 - surface, never crash
                result = error
            try:
                self.app.call_from_thread(self._apply_symbols, token, result)
            except Exception:  # noqa: BLE001 - screen may be gone
                return

        self.run_worker(work, thread=True, group="map-symbols", exit_on_error=False)

    def _apply_symbols(self, token: int, result: SymbolModel | Exception) -> None:
        if token != self._symbol_request:
            return
        if isinstance(result, Exception):
            self._symbol_model = None
            self._error = str(result)
        else:
            self._symbol_model = result
            self._error = None
        self._repaint()

    # ------------------------------------------------------------- paint

    def _vm(self) -> MapVM | None:
        if self._mode == "symbols":
            if self._symbol_model is None:
                return None
            return build_symbol_vm(self._symbol_model, selected=self._selected)
        if self._model is None:
            return None
        return build_map_vm(
            self._model,
            mode=self._mode,
            focus=self._focus,
            selected=self._selected,
            expanded=self._expanded if self._mode == "clusters" else None,
        )

    def _repaint(self) -> None:
        header = self.query_one("#map-header", Static)
        canvas = self.query_one("#map-canvas", Static)
        inspector = self.query_one("#map-inspector", Static)
        if self.size.width < self.MIN_WIDTH or self.size.height < self.MIN_HEIGHT:
            canvas.update(
                Text(
                    "The map needs a larger window — about 60×20 or more.\n\n"
                    "It scrolls when the canvas is smaller than the graph.",
                    style=PALETTE["muted"],
                )
            )
            header.update("")
            inspector.update("")
            self.query_one("#map-matrix", Static).set_class(False, "on")
            return
        vm = self._vm()
        if vm is None:
            if self._error is not None:
                message = f"Map unavailable: {self._error}"
            elif self._mode == "symbols":
                message = "Scanning call sites…"
            elif self._model is None:
                message = "Building the map…"
            else:
                message = "No indexed files.\n\nRun: breezy-trace code index"
            canvas.update(Text(message, style=PALETTE["muted"]))
            header.update("")
            inspector.update("")
            self.query_one("#map-matrix", Static).set_class(False, "on")
            return
        if not vm.nodes:
            canvas.update(
                Text(
                    "No indexed files yet.\n\n"
                    "Run `breezy-trace code index` in this project,\n"
                    "then press r to rebuild the map.",
                    style=PALETTE["muted"],
                )
            )
            header.update(f"{self.project.name} · {vm.title}")
            inspector.set_class(self._inspector, "on")
            inspector.update(Text("Nothing selected.", style=PALETTE["faint"]))
            self.query_one("#map-matrix", Static).set_class(False, "on")
            return
        if self._mindmap and self._mode == "clusters" and self._model is not None:
            sel_key = vm.nodes[vm.selected].key if 0 <= vm.selected < len(vm.nodes) else None
            canvas.update(
                render_mindmap_text(
                    self._model,
                    root_label=self.project.name,
                    selected_key=sel_key,
                    expanded=self._expanded,
                )
            )
        else:
            canvas.update(render_map_text(vm))
        if vm.mode == "symbols" and vm.focus:
            where = (
                f"clusters › {self._focus} › {vm.focus}"
                if self._focus
                else f"symbols in {vm.focus}"
            )
        elif vm.mode == "files" and vm.focus:
            where = f"clusters › {vm.focus}"
        else:
            where = "clusters"
        header.update(f"{self.project.name} · {vm.title} · {where}")
        inspector.set_class(self._inspector, "on")
        inspector.update(self._inspector_text(vm))
        matrix = self.query_one("#map-matrix", Static)
        matrix.set_class(self._matrix, "on")
        matrix.update(self._matrix_text() if self._matrix else "")

    def _inspector_text(self, vm: MapVM) -> Text:
        out = Text()
        if not vm.nodes:
            out.append("Nothing selected.", style=PALETTE["faint"])
            return out
        node = vm.nodes[vm.selected]
        out.append(node.label, style=f"bold {PALETTE['primary']}")
        out.append("\n")
        out.append(node.detail, style=PALETTE["muted"])
        out.append("\n")
        if node.flags:
            legend = {
                "*": "changed since index",
                "C": "inside an import cycle",
                "~": "stale — re-run code index",
                "!": "failed to parse",
            }
            out.append("flags: ", style=PALETTE["faint"])
            out.append(
                "  ".join(legend.get(ch, ch) for ch in node.flags),
                style=PALETTE["dirty"],
            )
            out.append("\n")
        if self._model is not None or self._symbol_model is not None:
            if vm.mode == "symbols" and self._symbol_model is not None:
                symbol = self._symbol_model.node(node.key)
                if symbol is not None:
                    out.append(
                        f"{symbol.kind} · lines {symbol.line}-{symbol.end_line}\n",
                        style=PALETTE["faint"],
                    )
                    if symbol.external:
                        out.append(f"defined in {symbol.path}\n", style=PALETTE["faint"])
                    out.append(
                        "call sites are name-matched, not resolved\n", style=PALETTE["faint"]
                    )
                    edges_out = [e for e in self._symbol_model.edges if e.source == node.key]
                    edges_in = [e for e in self._symbol_model.edges if e.target == node.key]
                    out.append(f"calls {len(edges_out)} symbol(s)\n", style=PALETTE["muted"])
                    for edge in edges_out[:8]:
                        target = self._symbol_model.node(edge.target)
                        out.append(
                            f"  → {target.name if target else edge.target} (L{edge.line})\n",
                            style=PALETTE["muted"],
                        )
                    out.append(f"called by {len(edges_in)} symbol(s)\n", style=PALETTE["muted"])
                    for edge in edges_in[:8]:
                        source = self._symbol_model.node(edge.source)
                        out.append(
                            f"  ← {source.name if source else edge.source} (L{edge.line})\n",
                            style=PALETTE["muted"],
                        )
            elif node.kind == "cluster":
                members = [n for n in self._model.nodes if n.cluster == node.key]
                cluster = next((c for c in self._model.clusters if c.id == node.key), None)
                languages = sorted({n.language for n in members})
                tokens = sum(n.estimated_tokens for n in members)
                changed = sum(1 for n in members if n.changed_recently)
                edges = (
                    f"{cluster.internal_edges} internal + {cluster.crossing_edges} crossing"
                    if cluster is not None
                    else ""
                )
                out.append(
                    f"{len(members)} files · ~{tokens:,} tok"
                    + (f" · {edges} edges" if edges else "")
                    + "\n",
                    style=PALETTE["faint"],
                )
                if languages:
                    shown = ", ".join(languages[:6])
                    if len(languages) > 6:
                        shown += f" +{len(languages) - 6}"
                    out.append(f"languages: {shown}\n", style=PALETTE["muted"])
                if changed:
                    out.append(
                        f"{changed} file(s) changed since index\n",
                        style=PALETTE["warning"],
                    )
                out.append("files inside:\n", style=PALETTE["faint"])
                for member in members[:12]:
                    out.append(f"  {member.path}\n", style=PALETTE["muted"])
                if len(members) > 12:
                    out.append(f"  +{len(members) - 12} more\n", style=PALETTE["faint"])
                out.append(
                    "Enter: files with edges · click again: collapse\n",
                    style=PALETTE["faint"],
                )
            else:
                model_node = self._model.node(node.key)
                if isinstance(model_node, MapNode):
                    size_kb = model_node.size_bytes / 1024
                    size = f"{size_kb:.1f} KB" if size_kb >= 1 else f"{model_node.size_bytes} B"
                    out.append(
                        f"{model_node.language} · layer {model_node.layer} · "
                        f"{size} · ~{model_node.estimated_tokens:,} tok\n",
                        style=PALETTE["faint"],
                    )
                    out.append(
                        f"{model_node.symbol_count} symbols · {model_node.import_count} imports\n",
                        style=PALETTE["faint"],
                    )
                    if model_node.failed and model_node.parse_error:
                        out.append(
                            f"parse error: {model_node.parse_error}\n",
                            style=PALETTE["danger"],
                        )
                    edges_in = [e for e in self._model.edges if e.target == node.key]
                    edges_out = [e for e in self._model.edges if e.source == node.key]
                    out.append(f"imports {len(edges_out)} file(s)\n", style=PALETTE["muted"])
                    for edge in edges_out[:8]:
                        out.append(f"  → {edge.target}\n", style=PALETTE["muted"])
                    out.append(f"depended on by {len(edges_in)} file(s)\n", style=PALETTE["muted"])
                    for edge in edges_in[:8]:
                        out.append(f"  ← {edge.source}\n", style=PALETTE["muted"])
                    out.append(
                        "Enter: symbols inside · click again or e: open in editor\n",
                        style=PALETTE["faint"],
                    )
        if vm.notes:
            out.append("\n")
            for note in vm.notes[:4]:
                out.append(f"· {note}\n", style=PALETTE["faint"])
        return out

    @on(events.Click, "#map-canvas")
    def _canvas_click(self, event: events.Click) -> None:
        """Click selects a node; clicking it again activates it — a cluster
        expands into its files, a file (or symbol) opens in the editor.
        ``ctrl+click`` drills into symbols instead of opening the file."""
        vm = self._vm()
        if vm is None or not vm.nodes:
            return
        # The canvas has `padding: 0 1`, so content cell x starts one
        # column in from the widget edge; Click coords are widget-relative.
        hit = node_at(vm, event.x - 1, event.y)
        if hit is None:
            return
        if hit != self._selected:
            self._selected = hit
            self._repaint()
            return
        node = vm.nodes[hit]
        if node.kind == "cluster" and self._mode == "clusters" and not event.ctrl:
            # Click-again toggles the folder open inline on the same map.
            self._expanded = None if self._expanded == node.key else node.key
        elif (node.kind == "cluster" and self._mode == "clusters") or event.ctrl:
            self.action_zoom()
        elif node.kind in ("file", "symbol"):
            self.action_editor()
        self._repaint()

    # ------------------------------------------------------------- input

    def action_move(self, direction: str) -> None:
        vm = self._vm()
        if vm is None or not vm.nodes:
            return
        self._selected = spatial_move(vm, direction)
        self._repaint()

    def action_zoom(self) -> None:
        vm = self._vm()
        if vm is None or not vm.nodes:
            return
        node = vm.nodes[vm.selected]
        if node.kind == "cluster" and self._mode == "clusters":
            self._mode = "files"
            self._focus = node.key
            self._expanded = None
            self._selected = 0
            self._repaint()
        elif node.kind == "file" and self._mode in ("files", "clusters"):
            self._mode = "symbols"
            self._selected = 0
            self._symbol_model = None
            self._load_symbols(node.key)
            self._repaint()

    def action_back(self) -> None:
        if self._mode == "clusters" and self._expanded is not None:
            self._expanded = None
            self._repaint()
        elif self._mode == "symbols":
            self._mode = "files"
            self._symbol_model = None
            self._selected = 0
            self._repaint()
        elif self._mode == "files":
            self._mode = "clusters"
            self._focus = None
            self._selected = 0
            self._repaint()
        else:
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)

    def action_filter(self) -> None:
        widget = self.query_one("#map-filter", Input)
        widget.set_class(True, "on")
        widget.focus()

    @on(Input.Submitted, "#map-filter")
    def _filter_submitted(self, event: Input.Submitted) -> None:
        self._set_filter(event.value)

    @on(Input.Changed, "#map-filter")
    def _filter_changed(self, event: Input.Changed) -> None:
        self._set_filter(event.value)

    def _set_filter(self, value: str) -> None:
        self._filter = value.strip()
        widget = self.query_one("#map-filter", Input)
        if not self._filter:
            widget.set_class(False, "on")
        vm = self._vm()
        if vm is not None and self._filter:
            needle = self._filter.lower()
            for index, node in enumerate(vm.nodes):
                if needle in node.label.lower() or needle in node.detail.lower():
                    self._selected = index
                    break
        self._repaint()

    def action_inspector(self) -> None:
        self._inspector = not self._inspector
        self._repaint()

    def action_toggle_view(self) -> None:
        self._mindmap = not self._mindmap
        self._repaint()

    def action_matrix(self) -> None:
        self._matrix = not self._matrix
        self._repaint()

    def _matrix_text(self) -> Text:
        """Per-language rollup: files, symbols, imports, ~tokens, edges."""
        out = Text()
        if self._model is None or not self._model.nodes:
            out.append("No map data yet.", style=PALETTE["faint"])
            return out
        stats: dict[str, dict[str, int]] = {}
        for node in self._model.nodes:
            row = stats.setdefault(
                node.language, {"files": 0, "symbols": 0, "imports": 0, "tokens": 0}
            )
            row["files"] += 1
            row["symbols"] += node.symbol_count
            row["imports"] += node.import_count
            row["tokens"] += node.estimated_tokens
        edge_counts: dict[str, int] = {}
        for edge in self._model.edges:
            edge_counts[edge.language] = edge_counts.get(edge.language, 0) + 1
        out.append(
            f"{'language':<14}{'files':>6}{'symbols':>8}{'imports':>8}"
            f"{'~tokens':>10}{'edges':>7}\n",
            style=f"bold {PALETTE['primary']}",
        )
        totals = {"files": 0, "symbols": 0, "imports": 0, "tokens": 0}
        for language in sorted(stats, key=lambda lang: -stats[lang]["files"]):
            row = stats[language]
            for key in totals:
                totals[key] += row[key]
            out.append(
                f"{language:<14}{row['files']:>6}{row['symbols']:>8}{row['imports']:>8}"
                f"{row['tokens']:>10,}{edge_counts.get(language, 0):>7}\n",
                style=PALETTE["muted"],
            )
        out.append(
            f"{'total':<14}{totals['files']:>6}{totals['symbols']:>8}{totals['imports']:>8}"
            f"{totals['tokens']:>10,}{len(self._model.edges):>7}\n",
            style=f"bold {PALETTE['text']}",
        )
        if self._model.unresolved_imports:
            out.append(
                f"\n{len(self._model.unresolved_imports)} unresolved import string(s) "
                "(outside this map)\n",
                style=PALETTE["faint"],
            )
        out.append("~tokens are estimates (size ÷ 4); edges are resolved imports only.\n")
        return out

    def action_editor(self) -> None:
        """Open the selected file (or symbol's file) in the configured editor."""
        vm = self._vm()
        if vm is None or not vm.nodes:
            return
        node = vm.nodes[vm.selected]
        relative: str | None = None
        if vm.mode == "symbols" and self._symbol_model is not None:
            symbol = self._symbol_model.node(node.key)
            relative = symbol.path if symbol is not None else None
        elif node.kind == "file":
            relative = node.key
        if relative is None:
            self.notify("Select a file first.", title="Map")
            return
        target = Path(self.project.path) / relative
        try:
            message = launchers.open_target("editor", target)
        except launchers.LaunchError as error:
            self.notify(str(error), title="Could not open", severity="error", timeout=10)
            return
        self.notify(message)

    def action_rebuild(self) -> None:
        self._model = None
        self._load()
        self._repaint()
