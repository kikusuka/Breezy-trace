"""Journal tab: notes, tasks, decisions and the event timeline."""

import json

from breezy_trace.core.events import list_events
from breezy_trace.core.models import Project
from breezy_trace.core.resume import KIND_GLYPHS, SOURCE_BADGES
from breezy_trace.core.time import format_when
from breezy_trace.services.journal import JournalStore
from breezy_trace.ui.theme.glyphs import glyph

SECTION_ROWS_SHOWN = 5
TIMELINE_ROWS_SHOWN = 12


def _event_suffix(row) -> str:
    """Provenance badge plus an honesty marker for backfilled rows."""
    parts = [SOURCE_BADGES.get(row["source"], row["source"])]
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except (ValueError, AttributeError):
        meta = {}
    if meta.get("backfilled"):
        parts.append("imported")
    return "  ·  " + " · ".join(parts)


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
        pinned_notes = store.list_entries(project, limit=5, pinned=True)
        notes = store.list_entries(project, limit=12, pinned=False)
        tasks = store.list_tasks(project)
        active_decisions = store.list_decisions(project, limit=8, status="active")
        superseded_decisions = store.list_decisions(project, limit=8, status="superseded")
        today = self._now().date().isoformat()
        lines = [
            "PROJECT JOURNAL",
            "Capture context explicitly with the CLI. Nothing here is inferred.",
        ]
        bullet = glyph("bullet")
        open_node = glyph("node_open")
        if pinned_notes:
            lines.extend(["", f"PINNED NOTES ({len(pinned_notes)})"])
            lines.extend(
                bullet
                + " "
                + row["title"]
                + "  ["
                + format_when(row["created_at"], self._now())
                + "]"
                for row in pinned_notes
            )
        lines.extend(["", f"NOTES ({len(notes)})"])
        lines.extend(
            bullet + " " + row["title"] + "  [" + format_when(row["created_at"], self._now()) + "]"
            for row in notes
        )
        if not notes and not pinned_notes:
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
                for row in done_rows[:SECTION_ROWS_SHOWN]
            )
            if len(done_rows) > SECTION_ROWS_SHOWN:
                lines.append(f"… and {len(done_rows) - SECTION_ROWS_SHOWN} more")
        lines.extend(["", f"ACTIVE DECISIONS ({len(active_decisions)})"])
        lines.extend(
            bullet + " " + row["title"] + ": " + row["decision"] for row in active_decisions
        )
        if not active_decisions:
            lines.append("No decisions recorded.")
        if superseded_decisions:
            lines.extend(["", f"SUPERSEDED DECISIONS ({len(superseded_decisions)})"])
            lines.extend(
                bullet
                + " "
                + row["title"]
                + ": "
                + row["decision"]
                + "  [superseded "
                + format_when(row["superseded_at"], self._now())
                + "]"
                for row in superseded_decisions[:SECTION_ROWS_SHOWN]
            )
            if len(superseded_decisions) > SECTION_ROWS_SHOWN:
                lines.append(f"… and {len(superseded_decisions) - SECTION_ROWS_SHOWN} more")
        events = list_events(project.id, limit=TIMELINE_ROWS_SHOWN, db_path=self.registry.db_path)
        lines.extend(["", f"TIMELINE ({len(events)}) — who did what, newest first"])
        for row in events:
            kind_glyph = KIND_GLYPHS.get(row["kind"], "bullet")
            title = row["title"]
            if row["body"]:
                title += " — " + row["body"]
            lines.append(
                format_when(row["ts_utc"], self._now())
                + "  "
                + glyph(kind_glyph)
                + " "
                + f"{row['kind']:<9} "
                + title
                + _event_suffix(row)
            )
        if not events:
            lines.append("Nothing recorded yet.")
        lines.extend(
            [
                "",
                "Keys: n new note · N write a note in your editor · p pin one · t new task",
                "      d record decision · x complete a task · X reopen one · D supersede",
                "CLI: note TITLE · edit NOTE_ID · pin|unpin NOTE_ID · task TITLE [--priority high]",
                "CLI: done TASK_ID · reopen TASK_ID · decision TITLE DECISION [--supersedes ID]",
                "CLI: supersede OLD_ID NEW_ID · reinstate ID · decisions [--all] · journal · resume",
            ]
        )
        return "\n".join(lines)
