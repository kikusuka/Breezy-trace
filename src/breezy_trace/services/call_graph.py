"""Conservative, local-only Python call-site inspection.

Reports syntactic call expressions, not resolved call graph edges. Dynamic
dispatch, aliases, monkey-patching, and runtime imports make target claims unsafe.
"""

from __future__ import annotations

import ast
from pathlib import Path

from breezy_trace.core.models import Project
from breezy_trace.services.code_index import _git_python_paths, read_source_file


def _callee_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _callee_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    if isinstance(node, ast.Call):
        return f"{_callee_name(node.func)}(...)"
    if isinstance(node, ast.Subscript):
        return f"{_callee_name(node.value)}[...]"
    return ast.dump(node, include_attributes=False)[:160]


class _CallVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scope: list[str] = []
        self.records: list[dict[str, object]] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_Call(self, node: ast.Call) -> None:
        self.records.append(
            {
                "caller": ".".join(self.scope) or "<module>",
                "callee": _callee_name(node.func),
                "line": node.lineno,
                "resolution": "unresolved-syntax",
            }
        )
        self.generic_visit(node)


class PythonCallGraph:
    """Scan tracked and unignored Python files for call expressions."""

    def scan(
        self, project: Project, query: str | None = None, limit: int = 100
    ) -> list[dict[str, object]]:
        if not 1 <= limit <= 500:
            raise ValueError("Call-site limit must be between 1 and 500.")
        root = Path(project.path).resolve()
        needle = query.strip().casefold() if query else None
        results: list[dict[str, object]] = []

        for relative in _git_python_paths(root):
            raw = read_source_file(root, relative)
            if raw is None:
                continue
            for record in scan_python_source(relative, raw):
                item = {"path": relative, **record}
                searchable = f"{item['caller']} {item['callee']}".casefold()
                if needle and needle not in searchable:
                    continue
                results.append(item)
                if len(results) >= limit:
                    return results
        return results

    def scan_file(self, project: Project, relative: str) -> list[dict[str, object]]:
        """Call records for one file only — the map's symbol zoom uses this."""
        raw = read_source_file(Path(project.path).resolve(), relative)
        if raw is None:
            return []
        return [{"path": relative, **record} for record in scan_python_source(relative, raw)]


def scan_python_source(relative: str, raw: bytes) -> list[dict[str, object]]:
    """Parse one Python source blob into syntactic call records.

    Shared by ``PythonCallGraph.scan`` (repo-wide queries) and ``scan_file``
    (single-file zoom). Records are observations, never resolved edges.
    """
    try:
        tree = ast.parse(raw, filename=relative)
    except (SyntaxError, UnicodeDecodeError):
        return []
    visitor = _CallVisitor()
    visitor.visit(tree)
    return visitor.records
