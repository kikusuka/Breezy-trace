"""Settings tab: active project, theme and local preferences."""

from breezy_trace.core.config import database_path
from breezy_trace.core.models import Project
from breezy_trace.services.settings import load_settings
from breezy_trace.ui.theme import current_theme, theme_label


class SettingsView:
    """The settings workspace (``_settings``)."""

    def _settings(self, project: Project) -> str:
        return "\n".join(
            [
                "PROJECT SETTINGS",
                "",
                f"Active project: {project.name}",
                f"Project path: {project.path}",
                f"Database: {database_path()}",
                "",
                "APPEARANCE",
                f"Theme: {theme_label(current_theme())}  (press T or F2 to switch)",
                f"Motion: {'on' if load_settings().get('motion', 'on') != 'off' else 'off'}  (breezy-trace config motion off)",
                "Glyphs: full / basic / ascii via BREEZY_TRACE_GLYPHS",
                "",
                "BACKUP & RESTORE",
                "Key: b  back up the database now",
                "Create a portable backup: breezy-trace backup",
                "Restore explicitly: breezy-trace restore FILE --yes",
                "Inspect this project: breezy-trace status · inspect · branches · resume",
                "",
                "EXIT NOTE",
                f"Leave a note on exit: {'on' if load_settings().get('exit_note', 'on') != 'off' else 'off'}  (press E to toggle, or: breezy-trace config exit_note off)",
                "",
                "INTEGRATIONS",
                "Claude Code and OpenCode metadata discovery are available.",
                "Other editor integrations are not yet implemented.",
                "",
                "HELP",
                "Press ? or F1 anywhere for every key and every manual feature.",
            ]
        )
