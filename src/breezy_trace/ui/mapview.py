"""Pure view-model and grid renderer for the project map screen.

No Textual imports: ``build_map_vm`` turns a ``core.map.MapModel`` into
positioned nodes and edges for a given zoom, and ``render_map`` draws the
result into a character grid using the active glyph set. The screen widget
in ``ui/screens/map.py`` is a thin shell around these two functions, so the
layout is unit-testable without a running app.

Honesty rules carried into the view:

- Cluster mode shows directory clusters; file mode shows the files of one
  focused cluster. Edges are only drawn when *both* endpoints are visible —
  hidden edges are counted and reported, never silently implied.
- At most ``MAX_EDGES_PER_NODE`` edges leave any one node (highest evidence
  weight first); the cap is stated in the view notes.
- File zoom is capped at ``MAX_FILE_NODES``; overflow is reported.
"""

from __future__ import annotations

from dataclasses import dataclass

from breezy_trace.core.map import MapCluster, MapModel, MapNode
from breezy_trace.ui.theme.glyphs import glyph

MAX_EDGES_PER_NODE = 6
MAX_FILE_NODES = 300
GAP_X = 5
GAP_Y = 1
MARGIN = 2
CLUSTER_W_CAP = 28
FILE_W_CAP = 34


@dataclass(frozen=True, slots=True)
class VMNode:
    """A positioned box on the map grid."""

    key: str  # cluster id or file path — the focus/selection identity
    kind: str  # "cluster" | "file"
    x: int
    y: int
    w: int
    h: int
    layer: int
    label: str
    detail: str
    flags: str = ""  # honesty markers: * changed, C cycle, ~ stale, ! failed

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2


@dataclass(frozen=True, slots=True)
class VMEdge:
    """A routed connector between two visible nodes."""

    x1: int
    y1: int
    x2: int
    y2: int
    kind: str  # "import" | "call-site"


@dataclass(frozen=True, slots=True)
class MapVM:
    """Everything the renderer needs for one frame."""

    mode: str  # "clusters" | "files"
    focus: str | None
    nodes: tuple[VMNode, ...]
    edges: tuple[VMEdge, ...]
    width: int
    height: int
    selected: int
    title: str
    notes: tuple[str, ...] = ()


def _flag_marks(*, changed: bool, cycle: bool, stale: bool, failed: bool) -> str:
    return "".join(
        mark for mark, on in (("*", changed), ("C", cycle), ("~", stale), ("!", failed)) if on
    )


def _visible_items(model: MapModel, mode: str, focus: str | None) -> tuple[list[object], list[str]]:
    """Nodes/clusters to draw plus honesty notes about what was hidden."""
    notes: list[str] = []
    if mode == "files" and focus is not None:
        files = [node for node in model.nodes if node.cluster == focus]
        if len(files) > MAX_FILE_NODES:
            notes.append(
                f"Showing first {MAX_FILE_NODES} of {len(files)} files; "
                "the rest are hidden by the node cap."
            )
            files = files[:MAX_FILE_NODES]
        return files, notes
    clusters = sorted(model.clusters, key=lambda c: (c.layer, c.id))
    if not model.nodes:
        notes.append("No indexed files — run: breezy-trace code index")
    return clusters, notes


def _cluster_edges(model: MapModel) -> list[tuple[str, str, int]]:
    """Dedup cluster -> cluster edges with evidence counts."""
    counts: dict[tuple[str, str], int] = {}
    node_cluster = {node.path: node.cluster for node in model.nodes}
    for edge in model.edges:
        a = node_cluster.get(edge.source)
        b = node_cluster.get(edge.target)
        if a is not None and b is not None and a != b:
            counts[(a, b)] = counts.get((a, b), 0) + edge.weight
    return [(a, b, n) for (a, b), n in sorted(counts.items())]


def _cap_edges(
    raw: list[tuple[str, str, str, int]],
) -> tuple[list[tuple[str, str, str]], int]:
    """Keep at most MAX_EDGES_PER_NODE per source, strongest first."""
    kept: list[tuple[str, str, str]] = []
    per_source: dict[str, int] = {}
    hidden = 0
    for source, target, kind, _weight in sorted(raw, key=lambda item: (-item[3], item[0], item[1])):
        if per_source.get(source, 0) >= MAX_EDGES_PER_NODE:
            hidden += 1
            continue
        per_source[source] = per_source.get(source, 0) + 1
        kept.append((source, target, kind))
    return kept, hidden


def build_map_vm(
    model: MapModel,
    *,
    mode: str = "clusters",
    focus: str | None = None,
    selected: int = 0,
) -> MapVM:
    """Lay out the visible nodes by layer and route visible edges."""
    if mode == "files" and focus is None:
        mode = "clusters"
    items, notes = _visible_items(model, mode, focus)

    # Column x positions: each layer's width is its widest node.
    by_layer: dict[int, list[object]] = {}
    for item in items:
        layer = item.layer if isinstance(item, (MapNode, MapCluster)) else 0
        by_layer.setdefault(layer, []).append(item)

    nodes: list[VMNode] = []
    cursor_x = MARGIN
    for layer in sorted(by_layer):
        column = sorted(by_layer[layer], key=_sort_key)
        prepared: list[tuple[object, int, int, str, str, str]] = []
        for item in column:
            if isinstance(item, MapCluster):
                w = min(max(len(item.id) + 4, 12), CLUSTER_W_CAP)
                prepared.append(
                    (
                        item,
                        w,
                        3,
                        item.id,
                        (
                            f"{item.node_count} files · {item.internal_edges} in + "
                            f"{item.crossing_edges} out"
                        ),
                        _flag_marks(
                            changed=item.changed_recently,
                            cycle=item.in_cycle,
                            stale=False,
                            failed=False,
                        ),
                    )
                )
            else:
                prepared.append(
                    (
                        item,
                        min(len(item.path) + 2, FILE_W_CAP),
                        1,
                        item.path,
                        (
                            f"{item.language} · {item.symbol_count} sym · "
                            f"{item.import_count} imp · ~{item.estimated_tokens} tok"
                        ),
                        _flag_marks(
                            changed=item.changed_recently,
                            cycle=item.in_cycle,
                            stale=item.stale,
                            failed=item.failed,
                        ),
                    )
                )
        col_w = max((p[1] for p in prepared), default=0)
        y = 0
        for item, w, h, label, detail, flags in prepared:
            nodes.append(
                VMNode(
                    key=item.id if isinstance(item, MapCluster) else item.path,
                    kind="cluster" if isinstance(item, MapCluster) else "file",
                    x=cursor_x,
                    y=y,
                    w=w,
                    h=h,
                    layer=layer,
                    label=label,
                    detail=detail,
                    flags=flags,
                )
            )
            y += h + GAP_Y
        cursor_x += col_w + GAP_X

    visible_keys = {node.key for node in nodes}
    key_to_node = {node.key: node for node in nodes}
    if mode == "clusters":
        raw = [
            (a, b, "import", n)
            for a, b, n in _cluster_edges(model)
            if a in visible_keys and b in visible_keys
        ]
    else:
        raw = []
        for edge in model.edges:
            if edge.source in visible_keys and edge.target in visible_keys:
                raw.append((edge.source, edge.target, edge.kind, edge.weight))
    kept, hidden_edges = _cap_edges(raw)
    if hidden_edges:
        notes.append(f"{hidden_edges} edge(s) hidden by the per-node cap.")

    routed: list[VMEdge] = []
    for source, target, kind in kept:
        a, b = key_to_node[source], key_to_node[target]
        # Exit the side facing the target; dependencies sit left, so most
        # edges leave the right edge and enter the left edge.
        if b.x >= a.x + a.w:
            x1, y1, x2, y2 = a.x + a.w, a.cy, b.x, b.cy
        elif b.x + b.w <= a.x:
            x1, y1, x2, y2 = a.x, a.cy, b.x + b.w, b.cy
        else:
            x1, y1, x2, y2 = a.cx, a.y + a.h, b.cx, b.y
        routed.append(VMEdge(x1, y1, x2, y2, kind))

    width = cursor_x if nodes else 0
    # Columns stack independently; total height is the tallest column.
    height = max((n.y + n.h for n in nodes), default=0)

    title = f"{len(model.nodes)} files · {len(model.edges)} edges · {len(model.clusters)} clusters"
    if model.indexed_at:
        title += f" · indexed {model.indexed_at}"
    for note in model.notes:
        notes.append(note)

    return MapVM(
        mode=mode,
        focus=focus,
        nodes=tuple(nodes),
        edges=tuple(routed),
        width=width,
        height=height + 1,
        selected=max(0, min(selected, len(nodes) - 1)) if nodes else 0,
        title=title,
        notes=tuple(notes),
    )


def _sort_key(item: object) -> str:
    if isinstance(item, MapCluster):
        return item.id
    if isinstance(item, MapNode):
        return item.path
    return ""


def spatial_move(vm: MapVM, direction: str) -> int:
    """``h j k l`` / arrows: nearest node centre in that direction."""
    if not vm.nodes:
        return 0
    current = vm.nodes[vm.selected]
    cx, cy = current.cx, current.cy
    best: tuple[float, int] | None = None
    for index, node in enumerate(vm.nodes):
        if index == vm.selected:
            continue
        nx, ny = node.cx, node.cy
        dx, dy = nx - cx, ny - cy
        if direction in ("h", "l") and dx >= 0:
            continue
        if direction == "r" and dx <= 0:
            continue
        if direction == "j" and dy <= 0:
            continue
        if direction == "k" and dy >= 0:
            continue
        score = abs(dx) + abs(dy) * 2 if direction in ("h", "l", "r") else abs(dy) + abs(dx) * 2
        if best is None or score < best[0]:
            best = (score, index)
    return best[1] if best else vm.selected


def _put(grid: list[list[str]], x: int, y: int, text: str) -> None:
    if 0 <= y < len(grid):
        row = grid[y]
        for offset, char in enumerate(text):
            if 0 <= x + offset < len(row):
                row[x + offset] = char


def _hline(grid: list[list[str]], x1: int, x2: int, y: int) -> None:
    for x in range(min(x1, x2), max(x1, x2) + 1):
        _put(grid, x, y, glyph("line_h"))


def _vline(grid: list[list[str]], x: int, y1: int, y2: int) -> None:
    for y in range(min(y1, y2), max(y1, y2) + 1):
        _put(grid, x, y, glyph("line_v"))


def render_map(vm: MapVM) -> list[str]:
    """Draw the VM into a character grid; selected node gets a marker."""
    width = max(vm.width, 10)
    height = max(vm.height, 3)
    grid = [[" "] * width for _ in range(height)]

    # Edges first so node boxes paint over the lines.
    for edge in vm.edges:
        mid_x = (edge.x1 + edge.x2) // 2
        _hline(grid, edge.x1, mid_x, edge.y1)
        _vline(grid, mid_x, edge.y1, edge.y2)
        _hline(grid, mid_x, edge.x2, edge.y2)
        # Arrowhead on the target side.
        if edge.x2 >= edge.x1:
            _put(grid, edge.x2 - 1, edge.y2, glyph("arrow_r"))
        else:
            _put(grid, edge.x2 + 1, edge.y2, glyph("arrow_l"))

    for node in vm.nodes:
        if node.kind == "cluster":
            tl, tr, bl, br = (
                glyph("corner_tl"),
                glyph("corner_tr"),
                glyph("corner_bl"),
                glyph("corner_br"),
            )
            h, v = glyph("line_h"), glyph("line_v")
            _put(grid, node.x, node.y, tl)
            _put(grid, node.x + node.w - 1, node.y, tr)
            _put(grid, node.x, node.y + node.h - 1, bl)
            _put(grid, node.x + node.w - 1, node.y + node.h - 1, br)
            for x in range(node.x + 1, node.x + node.w - 1):
                _put(grid, x, node.y, h)
                _put(grid, x, node.y + node.h - 1, h)
            for y in range(node.y + 1, node.y + node.h - 1):
                _put(grid, node.x, y, v)
                _put(grid, node.x + node.w - 1, y, v)
            _put(grid, node.x + 2, node.y, node.label)
            _put(grid, node.x + 2, node.y + 1, node.detail[: node.w - 4])
            if node.flags:
                _put(grid, node.x + node.w - 2 - len(node.flags), node.y, node.flags)
        else:
            text = node.label
            if node.flags:
                text += f" {node.flags}"
            _put(grid, node.x, node.y, text[: node.w])

    if vm.nodes:
        node = vm.nodes[vm.selected]
        _put(grid, max(node.x - 1, 0), node.y, glyph("sel"))

    return ["".join(row).rstrip() for row in grid]
