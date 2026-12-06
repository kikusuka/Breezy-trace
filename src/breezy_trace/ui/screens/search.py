"""Search view: results across every project's journal."""

from rich.text import Text

from breezy_trace.core.time import format_when
from breezy_trace.ui.text import _clean
from breezy_trace.ui.theme import PALETTE


class SearchView:
    """The search results body (``_search_text``)."""

    def _search_text(self) -> Text:
        query, rows = self._last_search
        out = Text()
        if not query:
            out.append("Press / to search every note, task and decision.\n", style=PALETTE["muted"])
            return out
        out.append(f"{len(rows)} result{'s' if len(rows) != 1 else ''} for ", style="bold")
        out.append(f'"{_clean(query)}"\n', style=f"bold {PALETTE['primary']}")
        if not rows:
            out.append(
                "\nNo matches in any project's notes, tasks or decisions.\n", style=PALETTE["muted"]
            )
        for row in rows:
            kind = row["kind"]
            if kind == "task":
                color = PALETTE["clean"] if row["status"] == "done" else PALETTE["dirty"]
                label = "task done" if row["status"] == "done" else "task"
            elif kind == "decision":
                color, label = PALETTE["decision"], "decision"
            else:
                color, label = PALETTE["primary"], "note"
            out.append("\n")
            out.append(f"{label:<10}", style=f"bold {color}")
            out.append(f"{_clean(row['project_name'])[:16]:<17}", style=PALETTE["muted"])
            out.append(_clean(row["title"]), style=f"bold {PALETTE['text']}")
            out.append(f"  {format_when(row['created_at'], self._now())}\n", style=PALETTE["faint"])
            detail = " ".join(_clean(row["snippet"] or row["detail"] or "").split())
            if detail:
                out.append(f"{'':<27}{detail[:90]}\n", style=PALETTE["muted"])
        out.append("\nEsc returns to the lobby · / searches again\n", style=PALETTE["faint"])
        return out
