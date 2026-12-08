"""Blast-radius queries over the code index: what depends on this file or symbol.

Impact answers "if I change X, what else is in the blast radius?" from the
indexed metadata only — no source is re-read here except by the call-site
scanner, which stays syntactic and unresolved (see ``call_graph``). Import
resolution currently covers Python modules via ``depgraph``; other languages
report their raw import strings without a resolved target.
"""

from __future__ import annotations

import posixpath
from contextlib import closing
from pathlib import Path
from typing import Any

from breezy_trace.core.database import connect
from breezy_trace.core.models import Project
from breezy_trace.services.call_graph import PythonCallGraph
from breezy_trace.services.depgraph import _resolve, module_map

_MAX_TARGETS = 10
_MAX_ROWS = 20


class CodeImpact:
    """Resolve a query to indexed files/symbols and report their dependents."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def impact(self, project: Project, query: str, limit: int = 50) -> dict[str, Any]:
        term = query.strip()
        if not term:
            raise ValueError("Impact query cannot be empty.")
        if not 1 <= limit <= 200:
            raise ValueError("Impact limit must be between 1 and 200.")

        notes: list[str] = []
        with closing(connect(self.db_path)) as connection, connection:
            registered = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?", (project.id,)
            ).fetchone()
            if not registered:
                raise ValueError("Project is not registered in this Breezy Trace database.")

            file_rows = connection.execute(
                """
                SELECT path, language FROM code_indexed_files
                WHERE project_id = ? AND path LIKE ? COLLATE NOCASE
                ORDER BY path LIMIT ?
                """,
                (project.id, f"%{term}%", _MAX_TARGETS),
            ).fetchall()
            symbol_rows = connection.execute(
                """
                SELECT path, name, qualified_name, kind, line, language
                FROM code_symbols
                WHERE project_id = ? AND (
                    name LIKE ? COLLATE NOCASE OR qualified_name LIKE ? COLLATE NOCASE
                )
                ORDER BY path, line LIMIT ?
                """,
                (project.id, f"%{term}%", f"%{term}%", _MAX_TARGETS),
            ).fetchall()

            reverse = self._python_reverse_edges(connection, project.id)
            files = [
                self._file_report(connection, project.id, dict(row), reverse) for row in file_rows
            ]
            symbols = [{**dict(row), "call_sites": []} for row in symbol_rows]

        # Call-site scans read source files; keep them outside the DB session.
        if symbols:
            graph = PythonCallGraph()
            for symbol in symbols:
                if symbol.get("language", "python") != "python":
                    continue
                name = str(symbol["name"])
                records = graph.scan(project, query=name, limit=limit)
                symbol["call_sites"] = [
                    {
                        "path": item["path"],
                        "line": item["line"],
                        "caller": item["caller"],
                        "callee": item["callee"],
                    }
                    for item in records
                    if item["callee"] == name or str(item["callee"]).endswith(f".{name}")
                ][:_MAX_ROWS]

        if not file_rows and not symbol_rows:
            notes.append(
                f"No indexed file or symbol matches {term!r}. Run: breezy-trace code index"
            )
        if any(str(row["language"]) != "python" for row in file_rows):
            notes.append(
                "Import resolution currently covers Python modules only; "
                "other languages list raw import strings without resolved targets."
            )

        return {
            "query": term,
            "files": files,
            "symbols": symbols,
            "notes": notes,
        }

    @staticmethod
    def _python_reverse_edges(connection: Any, project_id: str) -> dict[str, list[dict[str, Any]]]:
        """Map each Python file to the indexed import rows that target it.

        Mirrors ``depgraph.build_dependency_graph`` resolution but keeps the
        ``(importer, module, line)`` provenance for each reverse edge.
        """
        paths = [
            row["path"]
            for row in connection.execute(
                "SELECT path FROM code_indexed_files WHERE project_id = ? AND language = 'python'",
                (project_id,),
            )
        ]
        mapping = module_map(paths)
        names = {path: name for name, path in mapping.items()}
        reverse: dict[str, list[dict[str, Any]]] = {}
        rows = connection.execute(
            "SELECT path, module, line FROM code_imports "
            "WHERE project_id = ? AND language = 'python' ORDER BY path, line",
            (project_id,),
        )
        for row in rows:
            importer = row["path"]
            if importer not in names:
                continue
            is_package = posixpath.basename(importer) == "__init__.py"
            target = _resolve(row["module"], names[importer], is_package, mapping)
            if target and target != importer:
                reverse.setdefault(target, []).append(
                    {"path": importer, "module": row["module"], "line": row["line"]}
                )
        return reverse

    def _file_report(
        self,
        connection: Any,
        project_id: str,
        row: dict[str, Any],
        reverse: dict[str, list[dict[str, Any]]],
    ) -> dict[str, Any]:
        path = str(row["path"])
        symbols = [
            dict(item)
            for item in connection.execute(
                """
                SELECT name, qualified_name, kind, line, language
                FROM code_symbols WHERE project_id = ? AND path = ?
                ORDER BY line LIMIT ?
                """,
                (project_id, path, _MAX_ROWS),
            )
        ]
        imports = [
            {"module": item["module"], "line": item["line"], "language": item["language"]}
            for item in connection.execute(
                """
                SELECT module, line, language FROM code_imports
                WHERE project_id = ? AND path = ? ORDER BY line LIMIT ?
                """,
                (project_id, path, _MAX_ROWS),
            )
        ]
        depended = reverse.get(path, []) if row.get("language") == "python" else []
        return {
            "path": path,
            "language": row.get("language", "python"),
            "symbols": symbols,
            "imports": imports,
            "depended_on_by": depended[:_MAX_ROWS],
        }
