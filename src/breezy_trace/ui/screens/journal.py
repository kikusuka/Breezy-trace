"""Journal tab: notes, tasks and decisions for the active project."""

from breezy_trace.core.models import Project
from breezy_trace.core.time import format_when
from breezy_trace.services.journal import JournalStore
from breezy_trace.ui.theme.glyphs import glyph

DONE_TASKS_SHOWN = 5


def _task_suffix(row, today: str) -> str:
    """Priority, due and origin markers appended to a task title."""
    parts = []
    if row["priority"] != "normal":
        parts.append(row["priority"])
    if row["due"]:
        if row["due"] < today:
            parts.append(f"OVERDUE {row['due']}")
        else:
            parts.append(f"due {row['due']}")
    if row["origin"] == "todo":
        parts.append("from TODO")
    return "  ·  " + " · ".join(parts) if parts else ""


class JournalView:
    """The journal workspace (``_journal``)."""

    def _journal(self, project: Project) -> str:
        store = JournalStore(self.registry.db_path)
        notes = store.list_entries(project, limit=12)
        tasks = store.list_tasks(project)
        decisions = store.list_decisions(project, limit=8)
        today = self._now().date().isoformat()
        lines = [
            "PROJECT JOURNAL",
            "Capture context explicitly with the CLI. Nothing here is inferred.",
            "",
            f"NOTES ({len(notes)})",
        ]
        bullet = glyph("bullet")
        open_node = glyph("node_open")
        lines.extend(
            bullet + " " + row["title"] + "  [" + format_when(row["created_at"], self._now()) + "]"
            for row in notes
        )
        if not notes:
            lines.append('No notes recorded. Try: breezy-trace note "Next session" --body "..."')
        open_rows = [row for row in tasks if row["status"] == "open"]
        done_rows = [row for row in tasks if row["status"] != "open"]
        lines.extend(["", f"OPEN TASKS ({len(open_rows)})"])
        lines.extend(open_node + " " + row["title"] + _task_suffix(row, today) for row in open_rows)
        if not open_rows:
            lines.append("No open tasks.")
        if done_rows:
            lines.extend(["", f"DONE TASKS ({len(done_rows)})"])
            lines.extend(
                glyph("clean")
                + " "
                + row["title"]
                + "  ["
                + format_when(row["completed_at"], self._now())
                + "]"
                for row in done_rows[:DONE_TASKS_SHOWN]
            )
            if len(done_rows) > DONE_TASKS_SHOWN:
                lines.append(f"… and {len(done_rows) - DONE_TASKS_SHOWN} more")
        lines.extend(["", "RECENT DECISIONS"])
        lines.extend(bullet + " " + row["title"] + ": " + row["decision"] for row in decisions)
        if not decisions:
            lines.append("No decisions recorded.")
        lines.extend(
            [
                "",
                "Keys: n new note · N write a note in your editor · t new task · d record decision",
                "      x complete a task · X reopen one",
                "CLI: note TITLE · task TITLE [--priority high] [--due YYYY-MM-DD] · tasks [--all]",
                "CLI: done TASK_ID · reopen TASK_ID · decision TITLE DECISION · journal · resume",
            ]
        )
        return "\n".join(lines)
