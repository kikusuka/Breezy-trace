"""Project overview (Resume) screen."""

from datetime import date
from pathlib import Path

from rich.console import RenderableType
from rich.text import Text

from breezy_trace.core.models import Project
from breezy_trace.core.series import bucket_days
from breezy_trace.core.time import format_date, format_when
from breezy_trace.services.git import (
    changed_files,
    commit_activity,
    hot_files,
    inspect_details,
    inspect_status,
    recent_commits,
)
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.metrics import parse_since, since_digest, streaks
from breezy_trace.services.remotes import list_remotes, primary_remote
from breezy_trace.services.runners import detect_commands
from breezy_trace.ui.text import _clean, _heading, _segments_text
from breezy_trace.ui.theme import PALETTE, is_unavailable
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import HISTORY_DAYS
from breezy_trace.ui.visuals import bar, sparkline


class OverviewView:
    """The project page landing view (``_overview``)."""

    def _overview(self, project: Project) -> RenderableType:
        path = Path(project.path)
        status = inspect_status(path)
        daily = bucket_days(commit_activity(path, HISTORY_DAYS), HISTORY_DAYS, date.today())
        self._overview_state[project.id] = (status, daily)
        details = inspect_details(path)
        commits = recent_commits(path, limit=8)
        store = JournalStore(self.registry.db_path)
        notes = store.list_entries(project, limit=1)
        open_tasks = [row for row in store.list_tasks(project) if row["status"] == "open"]
        decisions = store.list_decisions(project, limit=1)

        header = Text()
        header.append(project.name, style=f"bold {PALETTE['text']}")
        header.append(f"\n{project.path}\n", style=PALETTE["faint"])
        remote = primary_remote(list_remotes(path))
        if remote is not None:
            header.append(remote.label, style=f"bold {PALETTE['primary']}")
            header.append("   press w to open it\n", style=PALETTE["faint"])
        else:
            header.append("Local only · no Git remote\n", style=PALETTE["muted"])

        out = Text()
        since = parse_since(self._since.get(project.id))
        digest = since_digest(path, since) if since is not None else None
        if digest is not None:
            self._append_digest(out, digest)
        _heading(out, "Working tree")
        if is_unavailable(status):
            out.append(f"{status.summary}\n", style=PALETTE["danger"])
        else:
            out.append(status.branch, style=f"bold {PALETTE['text']}")
            out.append("  ")
            out.append_text(_segments_text(status))
            out.append(
                f"\n{status.staged} staged · {status.modified} modified · "
                f"{status.untracked} untracked\n",
                style=PALETTE["muted"],
            )
            if not details.get("available", True):
                out.append(
                    "Git details unavailable (command failed or timed out)\n",
                    style=PALETTE["muted"],
                )
            else:
                if details["conflicts"]:
                    out.append(
                        f"{details['conflicts']} merge conflicts\n",
                        style=f"bold {PALETTE['danger']}",
                    )
                if details["stashes"]:
                    out.append(f"{details['stashes']} stashes\n", style=PALETTE["muted"])
        if not is_unavailable(status):
            total_changed, changes = changed_files(path, limit=8)
            letter_colors = {
                "A": PALETTE["clean"],
                "M": PALETTE["dirty"],
                "D": PALETTE["danger"],
                "R": PALETTE["primary"],
                "U": PALETTE["danger"],
                "?": PALETTE["faint"],
            }
            for letter, name in changes:
                out.append(
                    f"{letter}  ", style=f"bold {letter_colors.get(letter, PALETTE['text'])}"
                )
                shown = name if len(name) <= 46 else "…" + name[-45:]
                out.append(f"{_clean(shown)}\n")
            if total_changed > len(changes):
                out.append(f"+{total_changed - len(changes)} more files\n", style=PALETTE["muted"])
        recent = daily[-30:]
        streak, best = streaks(daily)
        out.append("Commits 30d  ", style=PALETTE["muted"])
        out.append(sparkline(recent), style=PALETTE["primary"])
        out.append(f"  {sum(recent)}\n", style=PALETTE["muted"])
        out.append(
            f"7d {sum(daily[-7:])} · streak {streak}d (best {best}d) · more on the Metrics tab (2)\n",
            style=PALETTE["muted"],
        )

        _heading(out, "Last note")
        if notes:
            note = notes[0]
            out.append(_clean(note["title"]), style=f"bold {PALETTE['text']}")
            out.append(
                f"  {format_when(note['created_at'], self._now())}\n", style=PALETTE["faint"]
            )
            body = _clean(note["body"]).strip()
            if body:
                snippet = " ".join(body.split())
                out.append(
                    (snippet[:200] + "…" if len(snippet) > 200 else snippet) + "\n",
                    style=PALETTE["muted"],
                )
        else:
            out.append("None yet · press n to write one\n", style=PALETTE["muted"])

        _heading(out, f"Open tasks ({len(open_tasks)})")
        for row in open_tasks[:6]:
            out.append(glyph("node_open") + " ", style=PALETTE["dirty"])
            out.append(_clean(row["title"]) + "\n")
        if len(open_tasks) > 6:
            out.append(f"+{len(open_tasks) - 6} more\n", style=PALETTE["muted"])
        if not open_tasks:
            out.append("No open tasks · press t to add one\n", style=PALETTE["muted"])
        else:
            out.append("t add · x complete\n", style=PALETTE["faint"])

        _heading(out, "Latest decision")
        if decisions:
            decision = decisions[0]
            out.append(_clean(decision["title"]), style=f"bold {PALETTE['decision']}")
            out.append(f"  {_clean(decision['decision'])}\n")
        else:
            out.append("None yet · press d to record one\n", style=PALETTE["muted"])

        side = Text()
        _heading(side, "Recent commits")
        for item in commits:
            side.append(f"{item['sha']}  ", style=PALETTE["primary"])
            side.append(f"{format_date(item['date'])}  ", style=PALETTE["faint"])
            side.append(f"{item['subject']}\n")
        if not commits:
            side.append("No local commits found.\n", style=PALETTE["muted"])

        hot = hot_files(path, days=30, limit=6)
        _heading(side, "Hot files", "most changed · 30 days")
        if hot:
            peak = hot[0][1]
            for name, count in hot:
                shown = name if len(name) <= 26 else "…" + name[-25:]
                side.append(f"{shown:<26} ", style=PALETTE["text"])
                side.append(bar(count, peak, 10), style=PALETTE["primary"])
                side.append(f" {count}\n", style=PALETTE["muted"])
        else:
            side.append("No changes in the last 30 days.\n", style=PALETTE["muted"])

        runnable = detect_commands(path)
        if runnable:
            _heading(side, "Run here", "press R to run one")
            for item in runnable[:6]:
                side.append(f"{item.label:<20}", style=PALETTE["text"])
                side.append(f"{item.source}\n", style=PALETTE["faint"])
            if len(runnable) > 6:
                side.append(f"+{len(runnable) - 6} more\n", style=PALETTE["muted"])

        out.rstrip()
        side.rstrip()
        self._parts["overview"] = (header, out, side)
        return self._columns_renderable("overview")
