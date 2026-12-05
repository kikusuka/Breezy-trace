"""Standup view: commits, finished work and next steps across projects."""

from datetime import UTC, datetime, timedelta

from rich.text import Text

from breezy_trace.services.standup import collect_standup, window_label
from breezy_trace.ui.text import _clean
from breezy_trace.ui.theme import PALETTE


class StandupView:
    """The standup report body (``_standup_text``)."""

    def _standup_text(self) -> Text:
        days = self._standup_days
        since = datetime.now(UTC) - timedelta(days=days)
        report = collect_standup(self.registry.db_path, self.registry.list_projects(), since)
        out = Text()
        out.append(f"Standup · {window_label(days)}", style=f"bold {PALETTE['text']}")
        out.append("   u cycles 1 / 3 / 7 days · Esc lobby\n", style=PALETTE["faint"])
        if not any(item.has_activity for item in report):
            out.append("\nNothing recorded in this window.\n", style=PALETTE["muted"])
        for item in report:
            if out.plain:
                out.append("\n")
            out.append(item.name, style=f"bold {PALETTE['primary']}")
            out.append("\n")
            for sha, _day, subject in item.commits:
                out.append(f"{'commit':<9}", style=f"bold {PALETTE['primary']}")
                out.append(f"{sha} ", style=PALETTE["faint"])
                out.append(f"{_clean(subject)[:70]}\n")
            for title in item.done:
                out.append(f"{'done':<9}", style=f"bold {PALETTE['clean']}")
                out.append(f"{_clean(title)[:80]}\n")
            for title, decision in item.decisions:
                out.append(f"{'decided':<9}", style=f"bold {PALETTE['decision']}")
                out.append(f"{_clean(title)}: {_clean(decision)[:60]}\n")
            for title in item.notes:
                out.append(f"{'note':<9}", style=f"bold {PALETTE['muted']}")
                out.append(f"{_clean(title)[:80]}\n")
            for title in item.next_up:
                out.append(f"{'next':<9}", style=f"bold {PALETTE['dirty']}")
                out.append(f"{_clean(title)[:80]}\n")
        out.append(
            "\nbreezy-trace standup  prints this as Markdown (add --days N)\n",
            style=PALETTE["faint"],
        )
        return out
