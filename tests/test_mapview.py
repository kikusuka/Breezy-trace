"""Project map view-model, grid renderer and screen (M38)."""

import asyncio
import subprocess
from pathlib import Path

from breezy_trace.core.database import connect
from breezy_trace.core.map import (
    MapCluster,
    MapEdge,
    MapModel,
    MapNode,
    SymbolEdge,
    SymbolModel,
    SymbolNode,
)
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.ui.mapview import (
    build_map_vm,
    build_symbol_vm,
    node_at,
    render_map,
    render_map_text,
    spatial_move,
)


def _model() -> MapModel:
    model = MapModel(project_id="p")
    model.indexed_at = "2025-01-01T00:00:00Z"
    model.nodes = [
        MapNode("a.py", "a.py", "python", "src", 0, 2, 1, 10, 40),
        MapNode("b.py", "b.py", "python", "src", 1, 1, 0, 10, 40, changed_recently=True),
        MapNode("c.py", "c.py", "python", "lib", 0, 3, 1, 10, 40, in_cycle=True),
    ]
    model.edges = [
        MapEdge("a.py", "b.py", "import", "python", (("a.py", 1),)),
        MapEdge("b.py", "c.py", "import", "python", (("b.py", 2),)),
    ]
    model.clusters = [
        MapCluster("src", "src", 1, 2, 1, 1, True, False, 20),
        MapCluster("lib", "lib", 0, 1, 0, 1, False, True, 10),
    ]
    return model


def test_vm_positions_clusters_by_layer() -> None:
    vm = build_map_vm(_model(), mode="clusters")
    by_key = {node.key: node for node in vm.nodes}
    assert by_key["lib"].layer == 0 and by_key["src"].layer == 1
    assert by_key["lib"].x < by_key["src"].x  # dependencies left
    assert vm.width > 0 and vm.height >= 3


def test_vm_draws_only_edges_with_both_endpoints_visible() -> None:
    model = _model()
    # Cluster graph: src -> lib edge exists (a->b? no: a,b in src; b->c crosses).
    vm = build_map_vm(model, mode="clusters")
    assert len(vm.edges) == 1  # src -> lib crossing edge only
    edge = vm.edges[0]
    assert edge.kind == "import"


def test_vm_files_mode_shows_one_cluster() -> None:
    vm = build_map_vm(_model(), mode="files", focus="src")
    assert {node.key for node in vm.nodes} == {"a.py", "b.py"}
    assert vm.focus == "src"
    # a.py -> b.py both visible: one edge.
    assert len(vm.edges) == 1


def test_render_map_draws_boxes_and_selection() -> None:
    vm = build_map_vm(_model(), mode="clusters", selected=0)
    lines = render_map(vm)
    text = "\n".join(lines)
    assert "src" in text and "lib" in text
    assert "files" in text  # cluster detail row
    assert "▶" in text  # selection marker (full glyphs in tests)


def test_spatial_move_picks_nearest_in_direction() -> None:
    vm = build_map_vm(_model(), mode="files", focus="src", selected=0)
    # a.py (layer 0) sits left of b.py (layer 1): r moves right, l back.
    assert vm.nodes[vm.selected].key == "a.py"
    moved = spatial_move(vm, "r")
    assert vm.nodes[moved].key == "b.py"
    vm_selected_b = build_map_vm(_model(), mode="files", focus="src", selected=moved)
    back = spatial_move(vm_selected_b, "l")
    assert vm_selected_b.nodes[back].key == "a.py"


def test_vm_expanded_cluster_lists_members_inline() -> None:
    """expanded= grows the cluster box and adds clickable file rows."""
    vm = build_map_vm(_model(), mode="clusters", expanded="src")
    cluster = next(n for n in vm.nodes if n.key == "src" and n.kind == "cluster")
    members = [n for n in vm.nodes if n.kind == "file" and n.y > cluster.y]
    assert {m.key for m in members} == {"a.py", "b.py"}
    assert cluster.h == 3 + 2  # border rows + label/detail + one row per file
    assert all(cluster.x < m.x and m.x + m.w <= cluster.x + cluster.w for m in members)
    # node_at prefers the member row over the folder box around it.
    member = members[0]
    assert node_at(vm, member.cx, member.cy) == vm.nodes.index(member)
    # The folder's own header still resolves to the cluster.
    assert node_at(vm, cluster.x + 2, cluster.y) == vm.nodes.index(cluster)
    # Collapsed (default) shows no member rows.
    plain = build_map_vm(_model(), mode="clusters")
    assert not any(n.kind == "file" for n in plain.nodes)


def test_vm_expanded_cluster_caps_members() -> None:
    model = _model()
    model.nodes = [
        MapNode(f"f{i}.py", f"f{i}.py", "python", "src", i, 1, 0, 5, 20) for i in range(12)
    ]
    model.clusters = [MapCluster("src", "src", 0, 12, 0, 0, False, False, 0)]
    vm = build_map_vm(model, mode="clusters", expanded="src")
    kinds = [n.kind for n in vm.nodes]
    assert kinds.count("file") == 8
    assert any(n.kind == "note" and "+4 more" in n.label for n in vm.nodes)


def test_node_at_hit_tests_node_boxes() -> None:
    vm = build_map_vm(_model(), mode="clusters")
    by_key = {node.key: node for node in vm.nodes}
    for node in by_key.values():
        index = vm.nodes.index(node)
        assert node_at(vm, node.cx, node.cy) == index
        assert node_at(vm, node.x, node.y) == index
    # Outside every box (beyond the grid) hits nothing.
    assert node_at(vm, 0, vm.height + 10) is None
    assert node_at(vm, vm.width + 10, 0) is None


def test_render_map_text_carries_theme_styles() -> None:
    """The themed renderer paints the same grid with palette colours."""
    vm = build_map_vm(_model(), mode="clusters")
    plain = "\n".join(render_map(vm))
    styled = render_map_text(vm)
    # Same visible text, plus colour spans.
    assert styled.plain.rstrip() == plain.rstrip()
    assert styled.spans
    assert all(span.style for span in styled.spans)
    # The selected node's marker is styled bold-primary.
    marker = next(span for span in styled.spans if span.style)
    assert "bold" in marker.style


def test_flags_survive_to_render() -> None:
    vm = build_map_vm(_model(), mode="files", focus="src")
    lines = render_map(vm)
    text = "\n".join(lines)
    assert "*" in text  # b.py changed marker


def test_symbol_vm_routes_call_sites() -> None:
    model = SymbolModel(path="main.py", language="python")
    model.nodes = [
        SymbolNode("main.py::run", "run", "run", "function", 3, 4, "main.py"),
        SymbolNode("lib.py::helper", "helper", "helper", "function", 1, 2, "lib.py", True),
    ]
    model.edges = [SymbolEdge("main.py::run", "lib.py::helper", 4)]
    model.layers = {"lib.py::helper": 0, "main.py::run": 1}

    vm = build_symbol_vm(model)

    assert vm.mode == "symbols" and vm.focus == "main.py"
    assert {node.kind for node in vm.nodes} == {"symbol"}
    assert len(vm.edges) == 1 and vm.edges[0].kind == "call-site"
    by_key = {node.key: node for node in vm.nodes}
    assert by_key["lib.py::helper"].x < by_key["main.py::run"].x
    text = "\n".join(render_map(vm))
    assert "run" in text and "helper" in text
    assert "name-matched" in vm.title


def _index_rows(db_path: Path, project_id: str) -> None:
    with connect(db_path) as connection, connection:
        for path in ("lib.py", "user.py"):
            connection.execute(
                """
                INSERT INTO code_indexed_files
                    (project_id, path, content_hash, indexed_at, language,
                     mtime_ns, size_bytes)
                VALUES (?, ?, 'h', '2025-01-01T00:00:00Z', 'python', 1, 100)
                """,
                (project_id, path),
            )
        connection.execute(
            "INSERT INTO code_imports (project_id, path, module, line, language)"
            " VALUES (?, 'user.py', 'lib', 1, 'python')",
            (project_id,),
        )


def test_map_screen_pilot(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    registry = ProjectRegistry()
    project = registry.register(root)
    _index_rows(registry.db_path, project.id)

    from breezy_trace.ui.app import TraceApp
    from breezy_trace.ui.screens.map import MapScreen

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(100, 30)) as pilot:
            app = pilot.app
            app.push_screen(MapScreen(project, registry.db_path))
            await pilot.pause()
            # Let the worker thread deliver the model.
            screen = app.screen
            assert isinstance(screen, MapScreen)
            deadline = asyncio.get_event_loop().time() + 10
            while screen._model is None and screen._error is None:
                assert asyncio.get_event_loop().time() < deadline, "map worker never delivered"
                await asyncio.sleep(0.05)
            await pilot.pause()
            vm = screen._vm()
            assert vm is not None and vm.nodes
            drawn = "\n".join(render_map(vm))
            assert "(root)" in drawn or "lib" in drawn or "user" in drawn
            # Enter on the first cluster drills into files.
            await pilot.press("enter")
            await pilot.pause()
            assert screen._mode == "files"
            assert screen._focus == "(root)"
            inspector = app.screen.query_one("#map-inspector")
            assert inspector.has_class("on")
            # Enter on a file drills into symbol zoom (call-site scan).
            await pilot.press("enter")
            await pilot.pause()
            deadline = asyncio.get_event_loop().time() + 10
            while screen._symbol_model is None and screen._error is None:
                assert asyncio.get_event_loop().time() < deadline, "symbol worker never delivered"
                await asyncio.sleep(0.05)
            await pilot.pause()
            assert screen._mode == "symbols"
            assert screen._vm() is not None and screen._vm().mode == "symbols"
            # Esc steps back out to the file list.
            await pilot.press("escape")
            await pilot.pause()
            assert screen._mode == "files"
            # m toggles the language matrix; e hands the file to the editor.
            await pilot.press("m")
            await pilot.pause()
            matrix = app.screen.query_one("#map-matrix")
            assert matrix.has_class("on")
            assert "language" in screen._matrix_text().plain
            opened: list[Path] = []

            def fake_open(kind: str, path: Path) -> str:
                opened.append(path)
                return "ok"

            monkeypatch.setattr("breezy_trace.services.launchers.open_target", fake_open)
            await pilot.press("e")
            await pilot.pause()
            assert opened and opened[0].name == "lib.py"
            await pilot.press("m")
            await pilot.pause()
            assert not matrix.has_class("on")

    asyncio.run(exercise())


def test_map_screen_click_select_and_zoom(tmp_path: Path, monkeypatch) -> None:
    """Mouse: click selects a node (inspector follows); clicking the
    already-selected node drills in, same as Enter."""
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    registry = ProjectRegistry()
    project = registry.register(root)
    _index_rows(registry.db_path, project.id)

    from breezy_trace.ui.app import TraceApp
    from breezy_trace.ui.screens.map import MapScreen

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(100, 30)) as pilot:
            app = pilot.app
            screen = MapScreen(project, registry.db_path)
            app.push_screen(screen)
            await pilot.pause()
            deadline = asyncio.get_event_loop().time() + 10
            while screen._model is None and screen._error is None:
                assert asyncio.get_event_loop().time() < deadline
                await asyncio.sleep(0.05)
            await pilot.pause()

            def click_node(index: int) -> None:
                vm = screen._vm()
                assert vm is not None
                node = vm.nodes[index]
                # offset is widget-relative; +1 x for the canvas's left padding
                return pilot.click("#map-canvas", offset=(node.cx + 1, node.cy))

            # Clusters mode: one node, already selected — a click expands
            # the folder inline on the same map (mode stays "clusters").
            await click_node(0)
            await pilot.pause()
            assert screen._mode == "clusters"
            assert screen._expanded == "(root)"
            vm = screen._vm()
            assert vm is not None and any(n.kind == "file" for n in vm.nodes)
            # Enter drills into the dedicated files view with edges.
            await pilot.press("enter")
            await pilot.pause()
            assert screen._mode == "files"

            # Files mode: two files. Click the second to select it.
            vm = screen._vm()
            assert vm is not None and len(vm.nodes) == 2
            await click_node(1)
            await pilot.pause()
            assert screen._selected == 1
            inspector = app.screen.query_one("#map-inspector")
            assert inspector.has_class("on")
            # Click it again: a file opens in the editor.
            opened: list[Path] = []

            def fake_open(kind: str, path: Path) -> str:
                opened.append(path)
                return "ok"

            monkeypatch.setattr("breezy_trace.services.launchers.open_target", fake_open)
            await click_node(1)
            await pilot.pause()
            assert opened and opened[0].name == Path(vm.nodes[1].key).name
            # ctrl+click drills into symbols instead.
            await pilot.click(
                "#map-canvas",
                offset=(vm.nodes[1].cx + 1, vm.nodes[1].cy),
                control=True,
            )
            await pilot.pause()
            deadline = asyncio.get_event_loop().time() + 10
            while screen._symbol_model is None and screen._error is None:
                assert asyncio.get_event_loop().time() < deadline
                await asyncio.sleep(0.05)
            await pilot.pause()
            assert screen._mode == "symbols"

            # Clicking empty canvas space changes nothing.
            await pilot.press("escape")
            await pilot.pause()
            assert screen._mode == "files"
            await pilot.click("#map-canvas", offset=(2, vm.height + 5))
            await pilot.pause()
            assert screen._mode == "files"

    asyncio.run(exercise())


def test_map_screen_adapts_to_size(tmp_path: Path, monkeypatch) -> None:
    """Below 100 columns the inspector docks as a bottom sheet; below
    60x20 the canvas explains the minimum size instead of drawing."""
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    registry = ProjectRegistry()
    project = registry.register(root)
    _index_rows(registry.db_path, project.id)

    from breezy_trace.ui.app import TraceApp
    from breezy_trace.ui.screens.map import MapScreen

    async def exercise() -> None:
        async with TraceApp(intro=False).run_test(size=(80, 30)) as pilot:
            app = pilot.app
            screen = MapScreen(project, registry.db_path)
            app.push_screen(screen)
            await pilot.pause()
            await asyncio.sleep(0.2)
            assert screen.has_class("narrow")
        async with TraceApp(intro=False).run_test(size=(50, 15)) as pilot:
            app = pilot.app
            screen = MapScreen(project, registry.db_path)
            app.push_screen(screen)
            await pilot.pause()
            await asyncio.sleep(0.2)
            canvas = app.screen.query_one("#map-canvas")
            content = canvas.content
            plain = content.plain if hasattr(content, "plain") else str(content)
            assert "larger window" in plain

    asyncio.run(exercise())
