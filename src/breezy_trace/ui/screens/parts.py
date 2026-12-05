"""Shared view-building blocks: digest, branch graph, dependency map, code stats."""

from contextlib import closing
from pathlib import Path

from rich.text import Text

from breezy_trace.core.database import connect
from breezy_trace.core.models import Project
from breezy_trace.core.time import format_when
from breezy_trace.services.depgraph import build_dependency_graph, is_test_path
from breezy_trace.services.git import commit_graph, parse_graph_line
from breezy_trace.services.metrics import SinceDigest
from breezy_trace.ui.text import _clean, _heading
from breezy_trace.ui.theme import PALETTE
from breezy_trace.ui.visuals import bar


class ViewParts:
    """Appendices reused by the overview, git and code screens."""

    def _append_digest(self, out: Text, digest: SinceDigest) -> None:
        ago = format_when(digest.since, self._now())
        _heading(out, "Since you last opened", ago)
        if digest.total_commits == 0:
            out.append("No new commits.\n", style=PALETTE["muted"])
            return
        plural = "s" if digest.total_commits != 1 else ""
        authors = "s" if digest.authors != 1 else ""
        out.append(
            f"{digest.total_commits} commit{plural} by {digest.authors} author{authors}",
            style=f"bold {PALETTE['text']}",
        )
        out.append(f"  +{digest.added}", style=PALETTE["clean"])
        out.append(f" -{digest.deleted}", style=PALETTE["danger"])
        out.append(f"  in {digest.files} files\n", style=PALETTE["muted"])
        for sha, author, subject in digest.commits[:4]:
            out.append(f"{sha} ", style=PALETTE["primary"])
            out.append(_clean(subject)[:56])
            out.append(f"  {_clean(author)}\n", style=PALETTE["faint"])
        if digest.total_commits > 4:
            out.append(f"+{digest.total_commits - 4} more\n", style=PALETTE["muted"])

    def _append_graph(self, out: Text, path: Path) -> None:
        lines = commit_graph(path, limit=28)
        _heading(out, "Branch graph", "local branches, cached remotes, HEAD")
        if not lines:
            out.append("No commits to draw.\n", style=PALETTE["muted"])
            return
        lanes = (
            PALETTE["primary"],
            PALETTE["decision"],
            PALETTE["clean"],
            PALETTE["dirty"],
            PALETTE["danger"],
        )
        for line in lines:
            graph, sha, refs, subject = parse_graph_line(line)
            for index, char in enumerate(graph):
                if char == "*":
                    out.append(char, style=f"bold {PALETTE['primary']}")
                elif char in "|/\\_-.":
                    out.append(char, style=lanes[(index // 2) % len(lanes)])
                else:
                    out.append(char)
            if not sha:
                out.append("\n")
                continue
            out.append(f"{sha} ", style=PALETTE["faint"])
            if refs:
                out.append("(", style=PALETTE["muted"])
                for position, ref in enumerate(refs):
                    if position:
                        out.append(", ", style=PALETTE["muted"])
                    if ref.startswith("tag:"):
                        style = PALETTE["dirty"]
                    elif "/" in ref and not ref.startswith("HEAD"):
                        style = PALETTE["decision"]
                    else:
                        style = f"bold {PALETTE['clean']}"
                    out.append(_clean(ref), style=style)
                out.append(") ", style=PALETTE["muted"])
            out.append(_clean(subject)[:70] + "\n")

    def _append_dependency_map(self, out: Text, project: Project) -> None:
        """Python import graph from the index: entry-point trees, hubs and cycles."""
        with closing(connect(self.registry.db_path)) as connection, connection:
            files = [
                row["path"]
                for row in connection.execute(
                    "SELECT path FROM code_indexed_files WHERE project_id = ? AND path LIKE '%.py'",
                    (project.id,),
                )
            ]
            imports = [
                (row["path"], row["module"])
                for row in connection.execute(
                    "SELECT path, module FROM code_imports WHERE project_id = ? AND path LIKE '%.py'",
                    (project.id,),
                )
            ]
        graph = build_dependency_graph(files, imports)
        if not graph.nodes:
            return
        cycles = graph.cycles()
        _heading(out, "Dependency map", "Python modules importing each other")
        out.append(
            f"{len(graph.nodes)} modules · {graph.edge_count} links · ", style=PALETTE["muted"]
        )
        out.append(
            f"{len(cycles)} import cycle{'s' if len(cycles) != 1 else ''}\n",
            style=PALETTE["danger"] if cycles else PALETTE["clean"],
        )
        entries = graph.entry_points()
        entries = [path for path in entries if not is_test_path(path)] or entries
        for root in entries[:2]:
            out.append("\n")
            for prefix, name, note in graph.tree(root, max_depth=3, max_children=5):
                out.append(prefix, style=PALETTE["muted"])
                if not prefix:
                    out.append(name, style=f"bold {PALETTE['primary']}")
                elif note == "cycle":
                    out.append(name, style=PALETTE["danger"])
                    out.append("  (cycle)", style=PALETTE["danger"])
                elif note == "more":
                    out.append(name, style=PALETTE["muted"])
                else:
                    out.append(name)
                out.append("\n")
        incoming = graph.fan_in()
        hubs = incoming.most_common(6)
        if hubs:
            _heading(out, "Most depended on", "imported by this many modules")
            for path, count in hubs:
                name = graph.names[path]
                shown = name if len(name) <= 30 else "…" + name[-29:]
                out.append(f"{shown:<30} ", style=PALETTE["text"])
                out.append(bar(count, hubs[0][1], 12), style=PALETTE["primary"])
                out.append(f" {count}\n", style=PALETTE["muted"])
        for cycle in cycles[:3]:
            _heading(out, "Import cycle")
            out.append(" -> ".join([*cycle, cycle[0]]) + "\n", style=PALETTE["danger"])

    def _append_code_stats(self, out: Text, project: Project) -> None:
        with closing(connect(self.registry.db_path)) as connection, connection:
            imports = connection.execute(
                "SELECT module, COUNT(*) AS n FROM code_imports WHERE project_id = ? "
                "GROUP BY module ORDER BY n DESC, module LIMIT 8",
                (project.id,),
            ).fetchall()
            heavy = connection.execute(
                "SELECT path, COUNT(*) AS n FROM code_symbols WHERE project_id = ? "
                "GROUP BY path ORDER BY n DESC, path LIMIT 8",
                (project.id,),
            ).fetchall()
        for title, rows, note in (
            ("Most imported modules", imports, "how often each is imported"),
            ("Files with most symbols", heavy, "functions, classes, methods"),
        ):
            if not rows:
                continue
            _heading(out, title, note)
            peak = rows[0]["n"]
            for row in rows:
                name = _clean(str(row[0]))
                shown = name if len(name) <= 30 else "…" + name[-29:]
                out.append(f"{shown:<30} ", style=PALETTE["text"])
                out.append(bar(row["n"], peak, 12), style=PALETTE["primary"])
                out.append(f" {row['n']}\n", style=PALETTE["muted"])
