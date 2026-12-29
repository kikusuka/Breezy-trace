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

from rich.text import Text

from breezy_trace.core.map import MapCluster, MapModel, MapNode, SymbolModel
from breezy_trace.ui.theme import PALETTE
from breezy_trace.ui.theme.glyphs import glyph

MAX_EDGES_PER_NODE = 6
MAX_FILE_NODES = 300
EXPANDED_MEMBER_CAP = 8
GAP_X = 7
GAP_Y = 2
MARGIN = 2
CLUSTER_W_CAP = 34
FILE_W_CAP = 42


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


def _layout_nodes(
    prepared: list[tuple[str, str, int, str, str, str, int, int]],
) -> tuple[list[VMNode], int, int]:
    """Column layout shared by every zoom: ``(key, kind, layer, label,
    detail, flags, w, h)`` entries become positioned ``VMNode``s."""
    by_layer: dict[int, list[tuple[str, str, int, str, str, str, int, int]]] = {}
    for item in prepared:
        by_layer.setdefault(item[2], []).append(item)

    nodes: list[VMNode] = []
    cursor_x = MARGIN
    for layer in sorted(by_layer):
        column = sorted(by_layer[layer], key=lambda item: item[3])
        col_w = max(item[6] for item in column)
        y = 0
        for key, kind, _layer, label, detail, flags, w, h in column:
            nodes.append(
                VMNode(
                    key=key,
                    kind=kind,
                    x=cursor_x,
                    y=y,
                    w=w,
                    h=h,
                    layer=_layer,
                    label=label,
                    detail=detail,
                    flags=flags,
                )
            )
            y += h + GAP_Y
        cursor_x += col_w + GAP_X

    width = cursor_x if nodes else 0
    height = max((n.y + n.h for n in nodes), default=0)
    return nodes, width, height + 1


def _route_edges(
    raw: list[tuple[str, str, str, int]], key_to_node: dict[str, VMNode]
) -> tuple[list[VMEdge], int]:
    """Cap edges per source, keep only visible endpoints, route elbows."""
    kept, hidden = _cap_edges(raw)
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
    return routed, hidden


def build_map_vm(
    model: MapModel,
    *,
    mode: str = "clusters",
    focus: str | None = None,
    selected: int = 0,
    expanded: str | None = None,
) -> MapVM:
    """Lay out the visible nodes by layer and route visible edges.

    ``expanded`` (clusters mode only) is a cluster id rendered open inline:
    its box grows to list member files as clickable rows, so the map stays
    one page instead of drilling into a separate view.
    """
    if mode == "files" and focus is None:
        mode = "clusters"
    items, notes = _visible_items(model, mode, focus)

    members_by_cluster: dict[str, list[MapNode]] = {}
    if mode == "clusters" and expanded is not None:
        members_by_cluster = {
            cluster.id: [n for n in model.nodes if n.cluster == cluster.id]
            for cluster in model.clusters
        }

    prepared: list[tuple[str, str, int, str, str, str, int, int]] = []
    for item in items:
        layer = item.layer if isinstance(item, (MapNode, MapCluster)) else 0
        if isinstance(item, MapCluster):
            w = min(max(len(item.id) + 4, 12), CLUSTER_W_CAP)
            h = 3
            if item.id == expanded:
                members = members_by_cluster.get(item.id, [])
                shown = min(len(members), EXPANDED_MEMBER_CAP)
                rows = shown + (1 if len(members) > shown else 0)
                h = 3 + rows
                longest = max((len(m.path) for m in members), default=0)
                w = min(max(w, longest + 6), 44)
            prepared.append(
                (
                    item.id,
                    "cluster",
                    layer,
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
                    w,
                    h,
                )
            )
        else:
            prepared.append(
                (
                    item.path,
                    "file",
                    layer,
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
                    min(len(item.path) + 2, FILE_W_CAP),
                    1,
                )
            )

    nodes, width, height = _layout_nodes(prepared)

    # Inline expansion: member files become clickable pseudo-nodes inside
    # the open cluster's box. They are appended last so existing node
    # indices (and therefore the selection) stay stable.
    if mode == "clusters" and expanded is not None:
        cluster_node = next((n for n in nodes if n.kind == "cluster" and n.key == expanded), None)
        if cluster_node is not None:
            members = members_by_cluster.get(expanded, [])
            for row, member in enumerate(members[:EXPANDED_MEMBER_CAP]):
                nodes.append(
                    VMNode(
                        key=member.path,
                        kind="file",
                        x=cluster_node.x + 2,
                        y=cluster_node.y + 2 + row,
                        w=cluster_node.w - 4,
                        h=1,
                        layer=cluster_node.layer,
                        label=member.path,
                        detail=(
                            f"{member.language} · {member.symbol_count} sym · "
                            f"{member.import_count} imp · ~{member.estimated_tokens} tok"
                        ),
                        flags=_flag_marks(
                            changed=member.changed_recently,
                            cycle=member.in_cycle,
                            stale=member.stale,
                            failed=member.failed,
                        ),
                    )
                )
            hidden_members = len(members) - EXPANDED_MEMBER_CAP
            if hidden_members > 0:
                nodes.append(
                    VMNode(
                        key="",
                        kind="note",
                        x=cluster_node.x + 2,
                        y=cluster_node.y + 2 + EXPANDED_MEMBER_CAP,
                        w=cluster_node.w - 4,
                        h=1,
                        layer=cluster_node.layer,
                        label=f"… +{hidden_members} more",
                        detail="Enter for the full file list",
                    )
                )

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
    routed, hidden_edges = _route_edges(raw, key_to_node)
    if hidden_edges:
        notes.append(f"{hidden_edges} edge(s) hidden by the per-node cap.")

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
        height=height,
        selected=max(0, min(selected, len(nodes) - 1)) if nodes else 0,
        title=title,
        notes=tuple(notes),
    )


def build_symbol_vm(model: SymbolModel, *, selected: int = 0) -> MapVM:
    """Lay out one file's symbols; call-site edges are syntactic only."""
    prepared: list[tuple[str, str, int, str, str, str, int, int]] = []
    for node in model.nodes[:MAX_FILE_NODES]:
        external = " · external" if node.external else ""
        prepared.append(
            (
                node.id,
                "symbol",
                model.layers.get(node.id, 0),
                node.name,
                f"{node.kind} · L{node.line}-{node.end_line}{external}",
                "",
                min(max(len(node.name) + 2, 8), FILE_W_CAP),
                1,
            )
        )
    nodes, width, height = _layout_nodes(prepared)
    key_to_node = {node.key: node for node in nodes}
    raw = [
        (edge.source, edge.target, "call-site", 1)
        for edge in model.edges
        if edge.source in key_to_node and edge.target in key_to_node
    ]
    routed, hidden = _route_edges(raw, key_to_node)
    notes = list(model.notes)
    if len(model.nodes) > MAX_FILE_NODES:
        notes.append(f"Showing first {MAX_FILE_NODES} of {len(model.nodes)} symbols.")
    if hidden:
        notes.append(f"{hidden} call-site edge(s) hidden by the per-node cap.")
    return MapVM(
        mode="symbols",
        focus=model.path,
        nodes=tuple(nodes),
        edges=tuple(routed),
        width=width,
        height=height,
        selected=max(0, min(selected, len(nodes) - 1)) if nodes else 0,
        title=(
            f"{model.path} · {len(model.nodes)} symbols · "
            f"{len(model.edges)} call sites (name-matched, not resolved)"
        ),
        notes=tuple(notes),
    )


def node_at(vm: MapVM, x: int, y: int) -> int | None:
    """Index of the node whose box contains grid cell ``(x, y)``, if any.

    Expanded cluster member rows sit inside their cluster's box, so the
    smallest containing rect wins — a member row beats the folder around it.
    """
    best: tuple[int, int] | None = None
    for index, node in enumerate(vm.nodes):
        if node.x <= x < node.x + node.w and node.y <= y < node.y + node.h:
            area = node.w * node.h
            if best is None or area < best[0]:
                best = (area, index)
    return best[1] if best is not None else None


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


def _put(
    grid: list[list[str]],
    sgrid: list[list[str]],
    x: int,
    y: int,
    text: str,
    style: str = "",
) -> None:
    if 0 <= y < len(grid):
        row, srow = grid[y], sgrid[y]
        for offset, char in enumerate(text):
            if 0 <= x + offset < len(row):
                row[x + offset] = char
                srow[x + offset] = style


def _hline(
    grid: list[list[str]],
    sgrid: list[list[str]],
    x1: int,
    x2: int,
    y: int,
    *,
    dash: bool = False,
    style: str = "",
) -> None:
    for index, x in enumerate(range(min(x1, x2), max(x1, x2) + 1)):
        if not dash or index % 2 == 0:
            _put(grid, sgrid, x, y, glyph("line_h"), style)


def _vline(
    grid: list[list[str]],
    sgrid: list[list[str]],
    x: int,
    y1: int,
    y2: int,
    *,
    dash: bool = False,
    style: str = "",
) -> None:
    for index, y in enumerate(range(min(y1, y2), max(y1, y2) + 1)):
        if not dash or index % 2 == 0:
            _put(grid, sgrid, x, y, glyph("line_v"), style)


_FLAG_STYLES = {"*": "flag_changed", "C": "flag_cycle", "~": "flag_stale", "!": "flag_failed"}


def _draw(vm: MapVM) -> tuple[list[list[str]], list[list[str]]]:
    """Paint the VM into parallel char/style grids.

    The style grid holds *role* names (never colours) so the same drawing
    serves the plain renderer and the themed one.
    """
    width = max(vm.width, 10)
    height = max(vm.height, 3)
    grid = [[" "] * width for _ in range(height)]
    sgrid = [[""] * width for _ in range(height)]

    # Edges first so node boxes paint over the lines. Call-site edges are
    # syntactic observations, drawn dashed to distinguish them from import
    # facts (ADR-014).
    for edge in vm.edges:
        edge_style = "edge_call" if edge.kind == "call-site" else "edge"
        mid_x = (edge.x1 + edge.x2) // 2
        _hline(
            grid, sgrid, edge.x1, mid_x, edge.y1, dash=edge.kind == "call-site", style=edge_style
        )
        _vline(
            grid, sgrid, mid_x, edge.y1, edge.y2, dash=edge.kind == "call-site", style=edge_style
        )
        _hline(
            grid, sgrid, mid_x, edge.x2, edge.y2, dash=edge.kind == "call-site", style=edge_style
        )
        # Arrowhead on the target side.
        if edge.x2 >= edge.x1:
            _put(grid, sgrid, edge.x2 - 1, edge.y2, glyph("arrow_r"), edge_style)
        else:
            _put(grid, sgrid, edge.x2 + 1, edge.y2, glyph("arrow_l"), edge_style)

    for index, node in enumerate(vm.nodes):
        selected = index == vm.selected
        if node.kind == "cluster":
            tl, tr, bl, br = (
                glyph("corner_tl"),
                glyph("corner_tr"),
                glyph("corner_bl"),
                glyph("corner_br"),
            )
            h, v = glyph("line_h"), glyph("line_v")
            _put(grid, sgrid, node.x, node.y, tl, "box")
            _put(grid, sgrid, node.x + node.w - 1, node.y, tr, "box")
            _put(grid, sgrid, node.x, node.y + node.h - 1, bl, "box")
            _put(grid, sgrid, node.x + node.w - 1, node.y + node.h - 1, br, "box")
            for x in range(node.x + 1, node.x + node.w - 1):
                _put(grid, sgrid, x, node.y, h, "box")
                _put(grid, sgrid, x, node.y + node.h - 1, h, "box")
            for y in range(node.y + 1, node.y + node.h - 1):
                _put(grid, sgrid, node.x, y, v, "box")
                _put(grid, sgrid, node.x + node.w - 1, y, v, "box")
            _put(
                grid,
                sgrid,
                node.x + 2,
                node.y,
                node.label,
                "sel_cluster" if selected else "cluster_label",
            )
            _put(grid, sgrid, node.x + 2, node.y + 1, node.detail[: node.w - 4], "detail")
            for offset, char in enumerate(node.flags):
                flag_x = node.x + node.w - 2 - len(node.flags) + offset
                _put(grid, sgrid, flag_x, node.y, char, _FLAG_STYLES.get(char, "flag"))
        else:
            label_style = "sel_label" if selected else "label"
            _put(grid, sgrid, node.x, node.y, node.label[: node.w], label_style)
            # Flags trail the label inside the node width, one space after it.
            flags = f" {node.flags}" if node.flags else ""
            for offset, char in enumerate(flags):
                cell = node.x + len(node.label) + offset
                if node.x <= cell < node.x + node.w:
                    role = _FLAG_STYLES.get(char, "flag") if char != " " else ""
                    _put(grid, sgrid, cell, node.y, char, role)

    if vm.nodes:
        node = vm.nodes[vm.selected]
        _put(grid, sgrid, max(node.x - 1, 0), node.y, glyph("sel"), "sel")

    return grid, sgrid


def render_map(vm: MapVM) -> list[str]:
    """Draw the VM into a character grid; selected node gets a marker."""
    grid, _sgrid = _draw(vm)
    return ["".join(row).rstrip() for row in grid]


def render_map_text(vm: MapVM) -> Text:
    """Themed rendering: same grid, colours resolved through ``PALETTE``."""
    roles = {
        "edge": PALETTE["faint"],
        "edge_call": PALETTE["accent"],
        "box": PALETTE["border"],
        "cluster_label": PALETTE["primary"],
        "label": PALETTE["text"],
        "detail": PALETTE["muted"],
        "sel": f"bold {PALETTE['primary']}",
        "sel_cluster": f"bold {PALETTE['primary']}",
        "sel_label": f"bold {PALETTE['text']}",
        "flag_changed": PALETTE["warning"],
        "flag_cycle": PALETTE["danger"],
        "flag_stale": PALETTE["faint"],
        "flag_failed": PALETTE["danger"],
        "flag": PALETTE["dirty"],
    }
    grid, sgrid = _draw(vm)
    out = Text()
    for y, (row, srow) in enumerate(zip(grid, sgrid, strict=True)):
        if y:
            out.append("\n")
        last = max((i for i, char in enumerate(row) if char != " "), default=-1)
        x = 0
        while x <= last:
            role = srow[x]
            end = x + 1
            while end <= last and srow[end] == role:
                end += 1
            chunk = "".join(row[x:end])
            style = roles.get(role)
            if style:
                out.append(chunk, style=style)
            else:
                out.append(chunk)
            x = end
    return out


def render_mindmap_text(
    model: MapModel,
    *,
    root_label: str,
    selected_key: str | None = None,
    expanded: str | None = None,
) -> Text:
    """Render the project map as a clean, zero-crossing horizontal mind map."""
    clusters = sorted(model.clusters, key=lambda c: (c.layer, c.id))
    members: dict[str, list[MapNode]] = {}
    for node in model.nodes:
        members.setdefault(node.cluster, []).append(node)
    for bucket in members.values():
        bucket.sort(key=lambda n: n.path)

    out = Text()
    inner = f"  {root_label}  "
    top_w = len(inner)
    stem = min(top_w // 2, 6)
    border_style = f"bold {PALETTE['primary']}"
    out.append("╭" + "─" * top_w + "╮\n", style=border_style)
    out.append("│", style=border_style)
    out.append(inner, style=f"bold {PALETTE['text']}")
    out.append("│\n", style=border_style)
    if clusters:
        out.append(
            "╰" + "─" * stem + "┬" + "─" * (top_w - stem - 1) + "╯\n",
            style=border_style,
        )
    else:
        out.append("╰" + "─" * top_w + "╯\n", style=border_style)
        return out

    pad = " " * (stem + 1)
    edge_style = PALETTE["faint"]
    for c_idx, cluster in enumerate(clusters):
        is_last = c_idx == len(clusters) - 1
        branch = "╰──▸ " if is_last else "├──▸ "
        cont = "     " if is_last else "│    "
        is_sel = selected_key == cluster.id
        out.append(pad + branch, style=edge_style)
        out.append(
            cluster.label,
            style=f"bold {PALETTE['primary']}" if is_sel else PALETTE["primary"],
        )
        c_files = members.get(cluster.id, [])
        syms = sum(n.symbol_count for n in c_files)
        f_noun = "file" if len(c_files) == 1 else "files"
        out.append(f"  ({len(c_files)} {f_noun} · {syms} sym)", style=PALETTE["muted"])
        if cluster.in_cycle:
            out.append("  C", style=PALETTE["danger"])
        if cluster.changed_recently:
            out.append("  *", style=PALETTE["warning"])
        out.append("\n")

        if expanded == cluster.id or len(clusters) <= 3:
            shown = c_files[:EXPANDED_MEMBER_CAP]
            for f_idx, node in enumerate(shown):
                f_last = f_idx == len(shown) - 1 and len(c_files) <= EXPANDED_MEMBER_CAP
                f_branch = "╰── " if f_last else "├── "
                f_sel = selected_key == node.path
                out.append(pad + cont + f_branch, style=edge_style)
                name = node.path.rsplit("/", 1)[-1]
                out.append(
                    name,
                    style=f"bold {PALETTE['text']}" if f_sel else PALETTE["text"],
                )
                marks = _flag_marks(
                    changed=node.changed_recently,
                    cycle=node.in_cycle,
                    stale=node.stale,
                    failed=node.failed,
                )
                if marks:
                    out.append(f"  {marks}", style=PALETTE["warning"])
                out.append(f"  {node.symbol_count} sym", style=PALETTE["faint"])
                out.append("\n")
            extra = len(c_files) - EXPANDED_MEMBER_CAP
            if extra > 0:
                out.append(pad + cont + f"╰── … +{extra} more\n", style=PALETTE["faint"])
    return out
