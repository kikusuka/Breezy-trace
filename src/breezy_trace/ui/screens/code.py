"""Code tab: index coverage plus dependency-map and symbol stats."""

from contextlib import closing

from rich.console import RenderableType

from breezy_trace.core.database import connect
from breezy_trace.core.models import Project
from breezy_trace.services.polyglot_index import LANGUAGE_EXTENSIONS
from breezy_trace.ui.text import _colorize
from breezy_trace.ui.theme.glyphs import glyph


class CodeView:
    """The code workspace (``_code``)."""

    def _code(self, project: Project) -> RenderableType:
        with closing(connect(self.registry.db_path)) as connection, connection:
            files = connection.execute(
                "SELECT language, COUNT(*) AS count FROM code_indexed_files "
                "WHERE project_id = ? GROUP BY language ORDER BY language",
                (project.id,),
            ).fetchall()
            symbols = connection.execute(
                "SELECT language, COUNT(*) AS count FROM code_symbols "
                "WHERE project_id = ? GROUP BY language ORDER BY language",
                (project.id,),
            ).fetchall()
            imports = connection.execute(
                "SELECT language, COUNT(*) AS count FROM code_imports "
                "WHERE project_id = ? GROUP BY language ORDER BY language",
                (project.id,),
            ).fetchall()
        lines = [
            "CODE INTELLIGENCE",
            "Maps symbols and imports locally. Source text is never stored.",
            "",
            "MAPPED FILES",
        ]
        lines.extend(f"{glyph('bullet')} {row['language']}: {row['count']}" for row in files)
        if not files:
            lines.append("No code mapped yet. Press i or run: breezy-trace code index")
        lines.extend(["", "SYMBOLS"])
        lines.extend(f"{glyph('bullet')} {row['language']}: {row['count']}" for row in symbols)
        if not symbols:
            lines.append("No symbols found.")
        lines.extend(["", "IMPORTS"])
        lines.extend(f"{glyph('bullet')} {row['language']}: {row['count']}" for row in imports)
        if not imports:
            lines.append("No imports found.")
        lines.extend(["", "PARSER SUPPORT"])
        lines.extend(
            f"{glyph('bullet')} {language}" for language in ["python", *sorted(LANGUAGE_EXTENSIONS)]
        )
        lines.extend(
            [
                "",
                "Key: i  index symbols and imports now",
                "Key: M  open the project map (Map tab works too)",
                "",
                "COMMANDS",
                "breezy-trace code index",
                "breezy-trace code languages",
                "breezy-trace code search QUERY",
                "breezy-trace code imports [QUERY]",
                "breezy-trace code calls [QUERY]",
            ]
        )
        text = _colorize("\n".join(lines))
        text.append("\n")
        self._append_code_stats(text, project)
        self._append_dependency_map(text, project)
        return text
