"""Journal tab: notes, tasks and decisions for the active project."""

from breezy_trace.core.models import Project
from breezy_trace.core.time import format_when
from breezy_trace.services.journal import JournalStore
from breezy_trace.ui.theme.glyphs import glyph


class JournalView:
    """The journal workspace (``_journal``)."""

    def _journal(self, project: Project) -> str:
        store = JournalStore(self.registry.db_path)
        notes = store.list_entries(project, limit=12)
        tasks = store.list_tasks(project)
        decisions = store.list_decisions(project, limit=8)
        lines = [
            "PROJECT JOURNAL",
            "Capture context explicitly with the CLI. Nothing here is inferred.",
            "",
            f"NOTES ({len(notes)})",
        ]
        bullet = glyph("bullet")
        open_node = glyph("node_open")
        lines.extend(
            bullet
            + " "
            + row["title"]
            + "  ["
            + format_when(row["created_at"], self._now())
            + "]"
            for row in notes
        )
        if not notes:
            lines.append('No notes recorded. Try: breezy-trace note "Next session" --body "..."')
        lines.extend(["", f"OPEN TASKS ({sum(row['status'] == 'open' for row in tasks)})"])
        lines.extend(open_node + " " + row["title"] for row in tasks if row["status"] == "open")
        if not any(row["status"] == "open" for row in tasks):
            lines.append("No open tasks.")
        lines.extend(["", "RECENT DECISIONS"])
        lines.extend(
            bullet + " " + row["title"] + ": " + row["decision"] for row in decisions
        )
        if not decisions:
            lines.append("No decisions recorded.")
        lines.extend(
            [
                "",
                "Keys: n new note · N write a note in your editor · t new task · d record decision · x complete a task",
                "CLI: note TITLE · task TITLE · tasks [--all] · done TASK_ID",
                "CLI: decision TITLE DECISION · journal · resume",
            ]
        )
        return "\n".join(lines)
