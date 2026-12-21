"""Project map: pure layout algorithms and DB/git assembly (M37)."""

import json
import subprocess
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.core.database import connect
from breezy_trace.core.map import (
    MapEdge,
    MapModel,
    MapNode,
    assign_clusters,
    estimate_tokens,
    finalize,
    layer_graph,
)
from breezy_trace.services.codemap import (
    _resolve_ts_import,
    build_map,
    build_symbol_view,
)
from breezy_trace.services.registry import ProjectRegistry


def _node(path: str, **overrides) -> MapNode:
    base = {
        "id": path,
        "path": path,
        "language": "python",
        "cluster": "",
        "layer": 0,
        "symbol_count": 1,
        "import_count": 0,
        "estimated_tokens": 10,
        "size_bytes": 40,
    }
    base.update(overrides)
    return MapNode(**base)


def test_estimate_tokens_rounds_up() -> None:
    assert estimate_tokens(0) == 0
    assert estimate_tokens(1) == 1
    assert estimate_tokens(4) == 1
    assert estimate_tokens(5) == 2
    assert estimate_tokens(4000) == 1000


def test_assign_clusters_merges_smallest_into_other() -> None:
    paths = (
        [f"a/f{i}.py" for i in range(5)]
        + [f"b/f{i}.py" for i in range(4)]
        + [f"c/f{i}.py" for i in range(3)]
        + [f"d/f{i}.py" for i in range(2)]
        + ["e/x.py", "top.py"]
    )
    clusters = assign_clusters(paths, max_clusters=4)
    # 6 clusters > 4: keep the 3 largest (a, b, c); the rest merge to "other".
    for cid, count in (("a", 5), ("b", 4), ("c", 3)):
        assert all(clusters[f"{cid}/f{i}.py"] == cid for i in range(count))
    assert clusters["d/f0.py"] == "other"
    assert clusters["e/x.py"] == "other"
    assert clusters["top.py"] == "other"
    # Under the limit nothing merges.
    small = assign_clusters(paths, max_clusters=12)
    assert small["top.py"] == "(root)"
    assert small["e/x.py"] == "e"


def test_layer_graph_orders_dependencies_and_marks_cycles() -> None:
    edges = {
        "a.py": {"b.py"},
        "b.py": {"c.py"},
        "c.py": {"b.py"},  # b<->c cycle
        "d.py": set(),
    }
    layers, cyclic = layer_graph(["a.py", "b.py", "c.py", "d.py"], edges)
    assert layers["a.py"] > layers["b.py"] == layers["c.py"]
    assert layers["d.py"] == 0
    assert cyclic == {"b.py", "c.py"}


def test_finalize_flags_changed_stale_and_cycles() -> None:
    model = MapModel(project_id="p")
    model.nodes = [_node("a.py"), _node("b.py"), _node("c.py")]
    model.edges = [MapEdge("a.py", "b.py", "import", "python", (("a.py", 1),))]
    model.edges.append(MapEdge("b.py", "c.py", "import", "python", (("b.py", 2),)))
    model.edges.append(MapEdge("c.py", "a.py", "import", "python", (("c.py", 3),)))
    finalize(model, changed_paths={"a.py"}, stale_paths={"c.py"})
    by_path = {node.path: node for node in model.nodes}
    assert by_path["a.py"].changed_recently
    assert by_path["c.py"].stale
    assert all(node.in_cycle for node in model.nodes)
    assert model.clusters and model.clusters[0].in_cycle


def _make_project(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    db_path = tmp_path / "trace.sqlite3"
    project = ProjectRegistry(db_path).register(root)
    return root, project, db_path


def _index_rows(db_path: Path, project_id: str, files: dict) -> None:
    """Insert index rows directly; ``files`` maps path -> row overrides."""
    with connect(db_path) as connection, connection:
        for path, info in files.items():
            language = info.get("language", "python")
            connection.execute(
                """
                INSERT INTO code_indexed_files
                    (project_id, path, content_hash, indexed_at, parse_error,
                     language, mtime_ns, size_bytes)
                VALUES (?, ?, 'h', ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    path,
                    info.get("indexed_at", "2025-01-01T00:00:00Z"),
                    info.get("parse_error"),
                    language,
                    info.get("mtime_ns", 1),
                    info.get("size_bytes", 100),
                ),
            )
            for module, line in info.get("imports", []):
                connection.execute(
                    "INSERT INTO code_imports (project_id, path, module, line, language)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (project_id, path, module, line, language),
                )
            for name, kind in info.get("symbols", []):
                connection.execute(
                    """
                    INSERT INTO code_symbols
                        (id, project_id, path, name, qualified_name, kind, line,
                         end_line, language)
                    VALUES (?, ?, ?, ?, ?, ?, 1, 5, ?)
                    """,
                    (f"{project_id}:{path}:{name}", project_id, path, name, name, kind, language),
                )


def test_build_map_resolves_python_edges_with_evidence(tmp_path: Path) -> None:
    root, project, db_path = _make_project(tmp_path)
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "b.py").write_text("x = 1\n", encoding="utf-8")
    (root / "a.py").write_text("import pkg.b\n", encoding="utf-8")
    _index_rows(
        db_path,
        project.id,
        {
            "pkg/__init__.py": {"imports": []},
            "pkg/b.py": {"symbols": [("helper", "function")]},
            "a.py": {"imports": [("pkg.b", 1), ("os", 2)]},
        },
    )

    model = build_map(db_path, project)

    assert {node.path for node in model.nodes} == {"pkg/__init__.py", "pkg/b.py", "a.py"}
    edges = {(edge.source, edge.target): edge for edge in model.edges}
    assert ("a.py", "pkg/b.py") in edges
    assert edges[("a.py", "pkg/b.py")].evidence == (("a.py", 1),)
    assert edges[("a.py", "pkg/b.py")].resolved
    assert "os" in model.unresolved_imports
    node = model.node("pkg/b.py")
    assert node.symbol_count == 1
    assert node.estimated_tokens == 25  # ceil(100/4)


def test_build_map_resolves_relative_ts_imports(tmp_path: Path) -> None:
    root, project, db_path = _make_project(tmp_path)
    (root / "src").mkdir()
    (root / "src" / "util.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (root / "src" / "main.ts").write_text(
        'import { x } from "./util";\nimport y from "react";\n', encoding="utf-8"
    )
    _index_rows(
        db_path,
        project.id,
        {
            "src/util.ts": {"language": "typescript"},
            "src/main.ts": {
                "language": "typescript",
                "imports": [("./util", 1), ("react", 2)],
            },
        },
    )

    model = build_map(db_path, project)

    edges = {(edge.source, edge.target) for edge in model.edges}
    assert ("src/main.ts", "src/util.ts") in edges
    assert "react" in model.unresolved_imports
    assert any("typescript" in note or "JavaScript" in note for note in model.notes) is False


def test_resolve_ts_import_index_and_parent(tmp_path: Path) -> None:
    indexed = {"src/a/b.ts", "src/c/index.ts", "src/c/d.ts"}
    assert _resolve_ts_import("./b", "src/a/main.ts", indexed) == "src/a/b.ts"
    assert _resolve_ts_import("../c", "src/a/main.ts", indexed) == "src/c/index.ts"
    assert _resolve_ts_import("../c/d.ts", "src/a/main.ts", indexed) == "src/c/d.ts"
    assert _resolve_ts_import("@/c", "src/a/main.ts", indexed) is None
    assert _resolve_ts_import("react", "src/a/main.ts", indexed) is None


def test_build_map_marks_stale_and_failed(tmp_path: Path) -> None:
    root, project, db_path = _make_project(tmp_path)
    target = root / "gone.py"
    target.write_text("x = 1\n", encoding="utf-8")
    stat = target.stat()
    _index_rows(
        db_path,
        project.id,
        {
            "gone.py": {"mtime_ns": stat.st_mtime_ns + 1, "size_bytes": stat.st_size},
            "bad.py": {"parse_error": "SyntaxError: bad"},
        },
    )

    model = build_map(db_path, project)

    assert model.node("gone.py").stale
    assert model.node("bad.py").failed
    assert any("failed to parse" in note for note in model.notes)


def test_build_map_empty_index_reports_note(tmp_path: Path) -> None:
    _root, project, db_path = _make_project(tmp_path)
    model = build_map(db_path, project)
    assert model.nodes == []
    assert any("code index" in note for note in model.notes)


def _run(monkeypatch, argv: list[str], cwd: Path) -> None:
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.chdir(cwd)
    cli.main()


def test_cli_map_json_and_text(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    registry = ProjectRegistry()
    project = registry.register(root)
    (root / "lib.py").write_text("def target():\n    return 1\n", encoding="utf-8")
    (root / "user.py").write_text("import lib\n", encoding="utf-8")
    _index_rows(
        registry.db_path,
        project.id,
        {
            "lib.py": {"symbols": [("target", "function")]},
            "user.py": {"imports": [("lib", 1)]},
        },
    )

    _run(monkeypatch, ["breezy-trace", "map"], root)
    text = capsys.readouterr().out
    assert "2 files" in text
    assert "1 import edges" in text

    _run(monkeypatch, ["breezy-trace", "map", "--json"], root)
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "map"
    assert payload["data"]["project_id"] == project.id
    assert len(payload["data"]["nodes"]) == 2
    assert payload["data"]["edges"][0]["target"] == "lib.py"

    _run(monkeypatch, ["breezy-trace", "map", "--plain"], root)
    plain = capsys.readouterr().out
    assert plain.startswith("project=")
    assert "file\tuser.py\t" in plain


def test_build_symbol_view_links_python_call_sites(tmp_path: Path) -> None:
    root, project, db_path = _make_project(tmp_path)
    (root / "lib.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (root / "main.py").write_text(
        "from lib import helper\n"
        "\n"
        "def run():\n"
        "    return helper()\n"
        "\n"
        "def main():\n"
        "    run()\n"
        "\n"
        "main()\n",
        encoding="utf-8",
    )
    _index_rows(
        db_path,
        project.id,
        {
            "lib.py": {"symbols": [("helper", "function")]},
            "main.py": {"symbols": [("run", "function"), ("main", "function")]},
        },
    )

    model = build_symbol_view(db_path, project, "main.py")

    assert model.language == "python"
    edges = {(edge.source, edge.target) for edge in model.edges}
    assert ("main.py::run", "lib.py::helper") in edges
    assert ("main.py::main", "main.py::run") in edges
    assert ("main.py::<module>", "main.py::main") in edges
    assert all(not edge.resolved for edge in model.edges)
    external = model.node("lib.py::helper")
    assert external is not None and external.external and external.path == "lib.py"
    # Callees layer left of their callers.
    assert model.layers["lib.py::helper"] < model.layers["main.py::run"]


def test_build_symbol_view_non_python_lists_symbols_without_edges(tmp_path: Path) -> None:
    root, project, db_path = _make_project(tmp_path)
    (root / "app.ts").write_text("export function go() { return 1; }\n", encoding="utf-8")
    _index_rows(
        db_path,
        project.id,
        {"app.ts": {"language": "typescript", "symbols": [("go", "function")]}},
    )

    model = build_symbol_view(db_path, project, "app.ts")

    assert model.language == "typescript"
    assert [node.name for node in model.nodes] == ["go"]
    assert model.edges == []
    assert any("Python only" in note for note in model.notes)


def test_build_symbol_view_unknown_file_notes_index(tmp_path: Path) -> None:
    _root, project, db_path = _make_project(tmp_path)
    model = build_symbol_view(db_path, project, "missing.py")
    assert model.nodes == [] and model.edges == []
    assert any("code index" in note for note in model.notes)
