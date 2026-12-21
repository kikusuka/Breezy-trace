"""Assemble a ``core.map.MapModel`` for a project from the code index.

This is the only place database rows, git signals and filesystem stat meet
the map model. Resolution rules:

- Python imports resolve through ``depgraph.module_map``/``_resolve`` —
  the same semantics ``code impact`` uses — with ``(path, line)`` evidence
  kept per edge.
- TypeScript/JavaScript resolve *relative* specifiers only
  (``./x``, ``../x``, ``/index`` suffixes, known extensions). Bare and
  alias specifiers stay unresolved and are reported, never drawn.
- Every other language contributes raw ``module`` strings to
  ``unresolved_imports``; no edges are invented for them.
"""

from __future__ import annotations

import posixpath
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from breezy_trace.core.database import connect
from breezy_trace.core.map import (
    MAX_EDGE_EVIDENCE,
    MAX_UNRESOLVED,
    TS_FAMILY,
    MapEdge,
    MapModel,
    MapNode,
    SymbolEdge,
    SymbolModel,
    SymbolNode,
    estimate_tokens,
    finalize,
    layer_graph,
)
from breezy_trace.core.models import Project
from breezy_trace.services import git
from breezy_trace.services.call_graph import PythonCallGraph
from breezy_trace.services.code_index import source_fingerprint
from breezy_trace.services.depgraph import _resolve, module_map

_JS_TS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
_MAX_CHANGED_LOOKBACK_DAYS = 90


def _resolve_ts_import(specifier: str, importer: str, indexed: set[str]) -> str | None:
    """Resolve a relative TS/JS specifier to an indexed path, or None."""
    if not specifier.startswith(("./", "../")):
        return None
    base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), specifier))
    candidates = [base]
    candidates += [base + ext for ext in _JS_TS_EXTENSIONS]
    candidates += [posixpath.join(base, "index" + ext) for ext in _JS_TS_EXTENSIONS]
    for candidate in candidates:
        if candidate in indexed:
            return candidate
    return None


def _changed_paths(project: Project, since_iso: str | None) -> set[str]:
    """Files touched recently: git history since the index snapshot plus
    uncommitted working-tree changes."""
    root = Path(project.path)
    changed: set[str] = set()
    if since_iso:
        try:
            since = datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
        except ValueError:
            since = None
        if since is not None:
            if since.tzinfo is None:
                since = since.replace(tzinfo=UTC)
            floor = datetime.now(UTC) - timedelta(days=_MAX_CHANGED_LOOKBACK_DAYS)
            if since < floor:
                since = floor
            changed.update(git.changed_paths_since(root, int(since.timestamp())))
    _, working = git.changed_files(root, limit=5000)
    for _, path in working:
        changed.add(path)
    return changed


def build_map(db_path: Path, project: Project) -> MapModel:
    """Build the file/cluster-level map for ``project``.

    Raises ``ValueError`` for unregistered or remote-only projects.
    """
    model = MapModel(project_id=project.id)
    root = Path(project.path)

    with closing(connect(db_path)) as connection, connection:
        registered = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project.id,)
        ).fetchone()
        if not registered:
            raise ValueError("Project is not registered in this Breezy Trace database.")

        file_rows = connection.execute(
            """
            SELECT path, language, mtime_ns, size_bytes, parse_error, indexed_at
            FROM code_indexed_files WHERE project_id = ? ORDER BY path
            """,
            (project.id,),
        ).fetchall()
        if not file_rows:
            model.notes.append("No files are indexed yet. Run: breezy-trace code index")
            return model

        symbol_counts = {
            row["path"]: row["n"]
            for row in connection.execute(
                """
                SELECT path, COUNT(*) AS n FROM code_symbols
                WHERE project_id = ? GROUP BY path
                """,
                (project.id,),
            )
        }
        import_counts = {
            row["path"]: row["n"]
            for row in connection.execute(
                """
                SELECT path, COUNT(*) AS n FROM code_imports
                WHERE project_id = ? GROUP BY path
                """,
                (project.id,),
            )
        }
        import_rows = connection.execute(
            """
            SELECT path, module, line, language FROM code_imports
            WHERE project_id = ? ORDER BY path, line
            """,
            (project.id,),
        ).fetchall()

    indexed_at_values = [row["indexed_at"] for row in file_rows if row["indexed_at"]]
    model.indexed_at = max(indexed_at_values) if indexed_at_values else None

    paths = [row["path"] for row in file_rows]
    indexed_set = set(paths)
    python_paths = [row["path"] for row in file_rows if row["language"] == "python"]
    py_mapping = module_map(python_paths)
    py_names = {path: name for name, path in py_mapping.items()}

    # Resolve edges, accumulating (source, target) -> evidence lines.
    evidence: dict[tuple[str, str], list[tuple[str, int]]] = {}
    unresolved: list[str] = []
    edge_languages: dict[tuple[str, str], str] = {}
    for row in import_rows:
        importer, module, line = row["path"], row["module"], row["line"]
        language = row["language"]
        target: str | None = None
        if language == "python" and importer in py_names:
            is_package = posixpath.basename(importer) == "__init__.py"
            target = _resolve(module, py_names[importer], is_package, py_mapping)
            if target == importer:
                target = None
        elif language in TS_FAMILY and importer in indexed_set:
            target = _resolve_ts_import(module, importer, indexed_set)
            if target == importer:
                target = None
        if target is not None and target in indexed_set:
            key = (importer, target)
            evidence.setdefault(key, []).append((importer, line))
            edge_languages.setdefault(key, language)
        elif language == "python" or language in TS_FAMILY:
            # Only count as unresolved when the import *could* have been local;
            # third-party/stdlib names are expected noise, reported once.
            unresolved.append(module)
        else:
            unresolved.append(module)

    stale_paths = _stale_paths(root, file_rows)
    changed_paths = _changed_paths(project, model.indexed_at)

    nodes: list[MapNode] = []
    languages: dict[str, int] = {}
    for row in file_rows:
        path = row["path"]
        size = int(row["size_bytes"] or 0)
        language = row["language"] or "python"
        languages[language] = languages.get(language, 0) + 1
        nodes.append(
            MapNode(
                id=path,
                path=path,
                language=language,
                cluster="",
                layer=0,
                symbol_count=int(symbol_counts.get(path, 0)),
                import_count=int(import_counts.get(path, 0)),
                estimated_tokens=estimate_tokens(size),
                size_bytes=size,
                parse_error=row["parse_error"],
            )
        )

    edges = [
        MapEdge(
            source=source,
            target=target,
            kind="import",
            language=edge_languages.get((source, target), "python"),
            evidence=tuple(items[:MAX_EDGE_EVIDENCE]),
            resolved=True,
        )
        for (source, target), items in sorted(evidence.items())
    ]

    model.nodes = nodes
    model.edges = edges
    model.unresolved_imports = sorted(set(unresolved))[:MAX_UNRESOLVED]
    model.languages = dict(sorted(languages.items()))
    finalize(model, changed_paths=changed_paths, stale_paths=stale_paths)

    unresolved_languages = sorted(
        {row["language"] for row in import_rows if row["language"] not in {"python"} | TS_FAMILY}
    )
    if unresolved_languages:
        model.notes.append(
            "Import resolution covers Python and relative TypeScript/JavaScript "
            f"only; raw imports from {', '.join(unresolved_languages)} are listed "
            "as unresolved, not drawn as edges."
        )
    if stale_paths:
        model.notes.append(
            f"{len(stale_paths)} indexed file(s) changed on disk since indexing; "
            "run: breezy-trace code index"
        )
    failed = sum(1 for row in file_rows if row["parse_error"])
    if failed:
        model.notes.append(f"{failed} file(s) failed to parse; see the inspector.")
    return model


def _stale_paths(root: Path, file_rows: Iterable[sqlite3.Row]) -> set[str]:
    """Indexed files whose ``(mtime_ns, size)`` fingerprint no longer matches."""
    stale: set[str] = set()
    for row in file_rows:
        fingerprint = source_fingerprint(root, row["path"])
        if fingerprint is None:
            stale.add(row["path"])  # deleted or unreadable since indexing
            continue
        if row["mtime_ns"] is None:
            continue  # pre-fingerprint rows can't be checked cheaply
        if fingerprint[0] != row["mtime_ns"] or (
            row["size_bytes"] is not None and fingerprint[1] != row["size_bytes"]
        ):
            stale.add(row["path"])
    return stale


MAX_SYMBOL_NODES = 200
MAX_EXTERNAL_SYMBOLS = 60
MODULE_SCOPE = "<module>"


def _symbol_id(path: str, qualified_name: str) -> str:
    return f"{path}::{qualified_name}"


def build_symbol_view(db_path: Path, project: Project, path: str) -> SymbolModel:
    """Symbol zoom for one file: its indexed symbols plus call-site edges.

    Call sites come from ``PythonCallGraph`` — a live AST scan of this one
    file — and are matched to symbols **by name only** (``resolved=False`),
    the same honest label ``code impact`` uses. Non-Python files get their
    symbols with no edges and a note saying why.
    """
    model = SymbolModel(path=path, language="")
    with closing(connect(db_path)) as connection, connection:
        registered = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project.id,)
        ).fetchone()
        if not registered:
            raise ValueError("Project is not registered in this Breezy Trace database.")
        file_row = connection.execute(
            """
            SELECT language, parse_error FROM code_indexed_files
            WHERE project_id = ? AND path = ?
            """,
            (project.id, path),
        ).fetchone()
        if file_row is None:
            model.notes.append("This file is not in the index. Run: breezy-trace code index")
            return model
        model.language = file_row["language"] or "python"
        symbol_rows = connection.execute(
            """
            SELECT name, qualified_name, kind, line, end_line
            FROM code_symbols WHERE project_id = ? AND path = ?
            ORDER BY line
            """,
            (project.id, path),
        ).fetchall()

    own: dict[str, SymbolNode] = {}
    for row in symbol_rows:
        qualified = row["qualified_name"] or row["name"]
        node = SymbolNode(
            id=_symbol_id(path, qualified),
            name=row["name"],
            qualified_name=qualified,
            kind=row["kind"],
            line=int(row["line"] or 1),
            end_line=int(row["end_line"] or row["line"] or 1),
            path=path,
        )
        own[node.qualified_name] = node
        own.setdefault(node.name, node)

    if model.language != "python":
        model.nodes = list(own.values())[:MAX_SYMBOL_NODES]
        model.notes.append(
            "Call sites are scanned for Python only; other languages show symbols without edges."
        )
        return model

    records = PythonCallGraph().scan_file(project, path)
    if not records:
        model.nodes = list(own.values())[:MAX_SYMBOL_NODES]
        if file_row["parse_error"]:
            model.notes.append(f"File failed to parse: {file_row['parse_error']}")
        else:
            model.notes.append("No call expressions found in this file.")
        return model

    # Resolve callee names against project symbols, but only for names this
    # file actually calls — keeps the lookup bounded on large repos.
    callee_names = sorted(
        {str(record["callee"]).split(".")[-1].split("(")[0] for record in records}
    )
    callees: dict[str, list[sqlite3.Row]] = {name: [] for name in callee_names}
    if callee_names:
        with closing(connect(db_path)) as connection, connection:
            placeholders = ",".join("?" for _ in callee_names)
            for row in connection.execute(
                f"""
                SELECT path, name, qualified_name, kind, line, end_line
                FROM code_symbols
                WHERE project_id = ? AND name IN ({placeholders})
                ORDER BY path, line
                """,
                (project.id, *callee_names),
            ):
                callees[row["name"]].append(row)

    nodes: dict[str, SymbolNode] = {}
    edges: dict[tuple[str, str], int] = {}
    unresolved_calls = 0
    external_dropped = 0

    def caller_node(scope: str) -> SymbolNode | None:
        if scope == MODULE_SCOPE:
            return nodes.get(_symbol_id(path, MODULE_SCOPE))
        return own.get(scope) or own.get(scope.split(".")[-1])

    # A synthetic <module> node captures top-level call expressions.
    if any(str(record["caller"]) == MODULE_SCOPE for record in records):
        module_node = SymbolNode(
            id=_symbol_id(path, MODULE_SCOPE),
            name="<module>",
            qualified_name=MODULE_SCOPE,
            kind="module",
            line=1,
            end_line=1,
            path=path,
        )
        nodes[module_node.id] = module_node
        own[MODULE_SCOPE] = module_node

    for record in records:
        caller = caller_node(str(record["caller"]))
        if caller is None:
            unresolved_calls += 1
            continue
        base = str(record["callee"]).split(".")[-1].split("(")[0]
        matches = callees.get(base, [])
        if not matches:
            unresolved_calls += 1
            continue
        # Prefer a same-file target; otherwise the first match by path order.
        chosen = next((row for row in matches if row["path"] == path), matches[0])
        qualified = chosen["qualified_name"] or chosen["name"]
        target_id = _symbol_id(chosen["path"], qualified)
        if chosen["path"] != path and target_id not in nodes:
            if sum(1 for n in nodes.values() if n.external) >= MAX_EXTERNAL_SYMBOLS:
                external_dropped += 1
                continue
            nodes[target_id] = SymbolNode(
                id=target_id,
                name=chosen["name"],
                qualified_name=qualified,
                kind=chosen["kind"],
                line=int(chosen["line"] or 1),
                end_line=int(chosen["end_line"] or chosen["line"] or 1),
                path=chosen["path"],
                external=True,
            )
        nodes.setdefault(caller.id, caller)
        key = (caller.id, target_id)
        line = int(record["line"])
        edges[key] = min(edges.get(key, line), line)

    for node in own.values():
        nodes.setdefault(node.id, node)

    model.nodes = list(nodes.values())[:MAX_SYMBOL_NODES]
    model.edges = [
        SymbolEdge(source=s, target=t, line=line) for (s, t), line in sorted(edges.items())
    ]
    adjacency: dict[str, set[str]] = {node.id: set() for node in model.nodes}
    for edge in model.edges:
        if edge.source in adjacency and edge.target in adjacency:
            adjacency[edge.source].add(edge.target)
    model.layers, _ = layer_graph([node.id for node in model.nodes], adjacency)

    if unresolved_calls:
        model.notes.append(
            f"{unresolved_calls} call(s) did not match an indexed symbol "
            "(name-matched only — dynamic calls are never resolved)."
        )
    if external_dropped:
        model.notes.append(f"{external_dropped} external call target(s) hidden by the node cap.")
    if any(edge.target.split("::", 1)[0] != path for edge in model.edges):
        model.notes.append("External targets are name-matched, not verified call edges.")
    return model
