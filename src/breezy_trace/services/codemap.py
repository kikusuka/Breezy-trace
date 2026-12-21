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
    estimate_tokens,
    finalize,
)
from breezy_trace.core.models import Project
from breezy_trace.services import git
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
