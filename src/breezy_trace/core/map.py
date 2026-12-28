"""Project map model: pure data plus deterministic layout algorithms.

``MapModel`` is the assembled, serialisable description of a repository's
indexed files, their symbols/imports counts, resolved import edges and
honesty flags (stale, failed, changed-recently, in-cycle). Everything here is
pure: no database, git, UI or clock imports — ``services.codemap`` gathers
the facts and this module decides shape (clusters, layers, condensation).

Honesty rules encoded in the data, not the renderer:

- ``import`` edges are facts: each carries ``evidence`` ``(path, line)``
  tuples from the index. An edge without evidence is a bug.
- ``call-site`` edges are syntactic observations only; ``resolved`` stays
  ``False`` and consumers must label them as such.
- Unresolved module strings are reported in ``unresolved_imports`` — they
  are never silently dropped and never drawn as edges.
- ``estimated_tokens`` is ``ceil(size_bytes / 4)`` — an estimate, labelled
  as such everywhere it is shown.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

MAX_CLUSTERS = 12
ROOT_CLUSTER = "(root)"
OTHER_CLUSTER = "other"
MAX_EDGE_EVIDENCE = 8
MAX_UNRESOLVED = 200

TS_FAMILY = frozenset({"typescript", "tsx", "javascript"})


@dataclass(frozen=True)
class MapNode:
    """One indexed file on the map."""

    id: str  # file path, unique within the model
    path: str
    language: str
    cluster: str
    layer: int
    symbol_count: int
    import_count: int
    estimated_tokens: int
    size_bytes: int
    changed_recently: bool = False
    in_cycle: bool = False
    stale: bool = False
    parse_error: str | None = None

    @property
    def failed(self) -> bool:
        return self.parse_error is not None


@dataclass(frozen=True)
class MapEdge:
    """A directed relationship between two files.

    ``kind`` is ``"import"`` (fact, resolved module -> file) or
    ``"call-site"`` (syntactic observation, ``resolved`` always False).
    ``evidence`` holds ``(path, line)`` tuples; for imports the path is the
    importer and the line is the import statement.
    """

    source: str
    target: str
    kind: str
    language: str
    evidence: tuple[tuple[str, int], ...] = ()
    resolved: bool = True

    @property
    def weight(self) -> int:
        return len(self.evidence)


@dataclass(frozen=True)
class MapCluster:
    """A directory-level grouping of file nodes."""

    id: str
    label: str
    layer: int
    node_count: int
    internal_edges: int
    crossing_edges: int
    changed_recently: bool
    in_cycle: bool
    estimated_tokens: int


@dataclass
class MapModel:
    """The whole map: nodes, edges, clusters and honesty metadata."""

    project_id: str
    nodes: list[MapNode] = field(default_factory=list)
    edges: list[MapEdge] = field(default_factory=list)
    clusters: list[MapCluster] = field(default_factory=list)
    unresolved_imports: list[str] = field(default_factory=list)
    languages: dict[str, int] = field(default_factory=dict)
    indexed_at: str | None = None
    notes: list[str] = field(default_factory=list)

    def node(self, path: str) -> MapNode | None:
        for node in self.nodes:
            if node.path == path:
                return node
        return None


@dataclass(frozen=True)
class SymbolNode:
    """One symbol on the symbol-zoom map.

    ``id`` is ``path::qualified_name`` so same-named symbols in different
    files never collide. ``external`` marks symbols defined outside the
    focused file — they appear as call targets but are not zoomable.
    """

    id: str
    name: str
    qualified_name: str
    kind: str
    line: int
    end_line: int
    path: str
    external: bool = False


@dataclass(frozen=True)
class SymbolEdge:
    """A syntactic call-site observation between two symbol nodes.

    ``resolved`` is always ``False``: the callee was matched by name only,
    exactly like ``code impact`` call sites — dynamic dispatch makes stronger
    claims unsafe.
    """

    source: str
    target: str
    line: int
    resolved: bool = False


@dataclass
class SymbolModel:
    """Symbol zoom for one file: its symbols plus name-matched call sites."""

    path: str
    language: str
    nodes: list[SymbolNode] = field(default_factory=list)
    edges: list[SymbolEdge] = field(default_factory=list)
    layers: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def node(self, node_id: str) -> SymbolNode | None:
        for node in self.nodes:
            if node.id == node_id:
                return node
        return None


def estimate_tokens(size_bytes: int) -> int:
    """``ceil(size_bytes / 4)`` — the single swappable token estimator."""
    return (size_bytes + 3) // 4 if size_bytes > 0 else 0


def cluster_id(path: str) -> str:
    """Top-level directory package, or ``(root)`` for top-level files."""
    directory = posixpath.dirname(path)
    if not directory:
        return ROOT_CLUSTER
    return directory.split("/", 1)[0]


def assign_clusters(paths: Iterable[str], max_clusters: int = MAX_CLUSTERS) -> dict[str, str]:
    """Map every path to a cluster id, merging the smallest into ``other``.

    Deterministic: counts are sorted by ``(-count, cluster_id)`` so equal
    sizes always resolve the same way.
    """
    paths = list(paths)
    counts: dict[str, int] = {}
    for path in paths:
        counts[cluster_id(path)] = counts.get(cluster_id(path), 0) + 1
    if len(counts) <= max_clusters:
        return {path: cluster_id(path) for path in paths}
    keep = {
        cid
        for cid, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[
            : max_clusters - 1
        ]
    }
    return {
        path: (cid if cid in keep else OTHER_CLUSTER)
        for path in paths
        for cid in (cluster_id(path),)
    }


def _strongly_connected(ids: Sequence[str], edges: Mapping[str, set[str]]) -> list[set[str]]:
    """Iterative Tarjan SCC over ``ids`` using ``edges`` adjacency.

    Iterative because map graphs can be thousands of files deep; recursion
    would hit the interpreter limit on pathological import chains.
    """
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    found: list[set[str]] = []
    counter = 0

    for root in sorted(ids):
        if root in index:
            continue
        work = [(root, iter(sorted(edges.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, targets = work[-1]
            advanced = False
            for target in targets:
                if target not in index:
                    index[target] = low[target] = counter
                    counter += 1
                    stack.append(target)
                    on_stack.add(target)
                    work.append((target, iter(sorted(edges.get(target, ())))))
                    advanced = True
                    break
                if target in on_stack:
                    low[node] = min(low[node], index[target])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: set[str] = set()
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.add(member)
                    if member == node:
                        break
                found.append(component)
    return found


def layer_graph(
    ids: Sequence[str], edges: Mapping[str, set[str]]
) -> tuple[dict[str, int], set[str]]:
    """Longest-path layering over the SCC-condensed DAG.

    Returns ``(layer per id, ids that sit inside a cycle)``. Cyclic members
    share one layer; dependencies flow left to right. Deterministic.
    """
    ids = sorted(set(ids))
    components = _strongly_connected(ids, edges)
    component_of = {member: i for i, comp in enumerate(components) for member in comp}
    cyclic = {member for comp in components if len(comp) > 1 for member in comp}
    # Self-loop counts as a cycle of one.
    for node in ids:
        if node in edges.get(node, ()):
            cyclic.add(node)

    # Condense to a DAG of components. Edges point importer -> imported, and
    # we want dependencies on the left, so a component's layer is
    # 1 + max(layer of its successors): sinks (pure dependencies) get 0.
    comp_ids = sorted({component_of[m] for m in ids})
    predecessors: dict[int, set[int]] = {cid: set() for cid in comp_ids}
    successors: dict[int, set[int]] = {cid: set() for cid in comp_ids}
    outdegree = dict.fromkeys(comp_ids, 0)
    for source in ids:
        for target in edges.get(source, ()):
            if target not in component_of:
                continue
            a, b = component_of[source], component_of[target]
            if a != b and b not in successors[a]:
                successors[a].add(b)
                predecessors[b].add(a)
                outdegree[a] += 1

    layer_of_comp: dict[int, int] = {}
    queue = sorted(cid for cid in comp_ids if outdegree[cid] == 0)
    while queue:
        cid = queue.pop(0)
        layer_of_comp[cid] = (
            0 if not successors[cid] else 1 + max(layer_of_comp[s] for s in successors[cid])
        )
        for pred in sorted(predecessors[cid]):
            outdegree[pred] -= 1
            if outdegree[pred] == 0:
                queue.append(pred)
                queue.sort()

    layers: dict[str, int] = {}
    for member, cid in component_of.items():
        layers[member] = layer_of_comp[cid]
    return layers, cyclic


def build_clusters(nodes: Sequence[MapNode], edges: Sequence[MapEdge]) -> list[MapCluster]:
    """Aggregate file nodes/edges into directory clusters with layers."""
    ids = [node.id for node in nodes]
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in ids}
    node_by_id = {node.id: node for node in nodes}
    for edge in edges:
        adjacency.setdefault(edge.source, set()).add(edge.target)
    _, cyclic_ids = layer_graph(ids, adjacency)
    node_cycle = {node.id: node.id in cyclic_ids for node in nodes}

    cluster_nodes: dict[str, list[MapNode]] = {}
    for node in nodes:
        cluster_nodes.setdefault(node.cluster, []).append(node)

    cluster_edges: dict[str, set[str]] = {}
    internal = 0
    crossing = 0
    for edge in edges:
        a = node_by_id[edge.source].cluster
        b = node_by_id[edge.target].cluster
        if a == b:
            internal += 1
        else:
            crossing += 1
            cluster_edges.setdefault(a, set()).add(b)

    cids = sorted(cluster_nodes)
    cluster_adjacency = {cid: set() for cid in cids}
    for a, targets in cluster_edges.items():
        cluster_adjacency.setdefault(a, set()).update(targets)
    cluster_layers, _ = layer_graph(cids, cluster_adjacency)

    per_cluster_internal: dict[str, int] = {}
    per_cluster_crossing: dict[str, int] = {}
    for edge in edges:
        a = node_by_id[edge.source].cluster
        b = node_by_id[edge.target].cluster
        if a == b:
            per_cluster_internal[a] = per_cluster_internal.get(a, 0) + 1
        else:
            per_cluster_crossing[a] = per_cluster_crossing.get(a, 0) + 1

    clusters: list[MapCluster] = []
    for cid in cids:
        members = cluster_nodes[cid]
        clusters.append(
            MapCluster(
                id=cid,
                label=cid,
                layer=cluster_layers.get(cid, 0),
                node_count=len(members),
                internal_edges=per_cluster_internal.get(cid, 0),
                crossing_edges=per_cluster_crossing.get(cid, 0),
                changed_recently=any(node.changed_recently for node in members),
                in_cycle=any(node_cycle[node.id] for node in members),
                estimated_tokens=sum(node.estimated_tokens for node in members),
            )
        )
    return sorted(clusters, key=lambda c: (c.layer, c.id))


def finalize(
    model: MapModel,
    *,
    changed_paths: Iterable[str] = (),
    stale_paths: Iterable[str] = (),
) -> MapModel:
    """Apply cluster assignment, layering and freshness flags to raw nodes.

    ``services.codemap`` builds nodes/edges with ``layer=0`` and no flags;
    this pass makes the model deterministic and complete.
    """
    changed = set(changed_paths)
    stale = set(stale_paths)
    paths = [node.path for node in model.nodes]
    assignments = assign_clusters(paths)
    ids = [node.id for node in model.nodes]
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in ids}
    for edge in model.edges:
        if edge.source in adjacency and edge.target in adjacency:
            adjacency[edge.source].add(edge.target)
    layers, cyclic = layer_graph(ids, adjacency)

    model.nodes = [
        MapNode(
            **{
                **node.__dict__,
                "cluster": assignments[node.path],
                "layer": layers.get(node.id, 0),
                "changed_recently": node.path in changed,
                "stale": node.path in stale,
                "in_cycle": node.id in cyclic,
            }
        )
        for node in model.nodes
    ]
    model.clusters = build_clusters(model.nodes, model.edges)
    return model
