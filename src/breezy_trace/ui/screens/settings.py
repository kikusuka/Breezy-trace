"""Settings tab: project context plus the global preference catalogue."""

from breezy_trace.core.config import database_path
from breezy_trace.core.models import Project
from breezy_trace.services.settings import settings_report
from breezy_trace.ui.theme import current_theme, theme_label


def _value_text(key: str, value: str) -> str:
    """Human-readable value for a setting row."""
    if key == "theme":
        return f"{value} · {theme_label(value)}"
    return value


class SettingsView:
    """The settings workspace (``_settings``)."""

    def _settings(self, project: Project) -> str:
        lines = [
            "THIS PROJECT",
            "",
            f"Active project: {project.name}",
            f"Project path: {project.path}",
            f"Database: {database_path()}",
            "",
            "PREFERENCES — APPLY TO EVERY PROJECT",
            "",
        ]
        for spec, value, _overridden in settings_report():
            row = f"  {spec.key:<10} {_value_text(spec.key, value)}"
            if spec.key == "theme" and value != current_theme():
                row += "  (applies on next launch)"
            lines.append(row)
        lines += [
            "",
            "  Theme cycles live with T / F2 · exit note toggles with E.",
            "  Every preference is also editable: breezy-trace config KEY VALUE",
            "",
            "APPEARANCE",
            "Glyphs: full / basic / ascii via BREEZY_TRACE_GLYPHS",
            "",
            "BACKUP & RESTORE",
            "Key: b  back up the database now",
            "Create a portable backup: breezy-trace backup",
            "Restore explicitly: breezy-trace restore FILE --yes",
            "Inspect this project: breezy-trace status · inspect · branches · resume",
            "",
            "INTEGRATIONS",
            "AI assistants — press : then 'Connect an AI assistant':",
            "Claude Code, Claude Desktop, Cursor, Windsurf or OpenCode.",
            "Agent session discovery is metadata-only; prompts are never read.",
            "",
            "HELP",
            "Press ? or F1 anywhere for every key and every manual feature.",
        ]
        return "\n".join(lines)
