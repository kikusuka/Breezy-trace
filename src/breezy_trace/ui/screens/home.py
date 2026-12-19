"""Lobby screen: every project, shared metrics and what needs attention."""

from datetime import date
from pathlib import Path

from rich.text import Text

from breezy_trace.core.lobby import build_lobby, left_off_label, state_age_label
from breezy_trace.core.series import rebucket
from breezy_trace.services.connect import any_connected
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.lobby import left_off_summaries
from breezy_trace.services.metrics import WEEKDAY_NAMES, lobby_metrics
from breezy_trace.services.registry import project_root_reason
from breezy_trace.services.settings import load_settings
from breezy_trace.ui import copy as ui_copy
from breezy_trace.ui.text import _clean, _heading, _kv
from breezy_trace.ui.theme import (
    HEAT,
    PALETTE,
    attention_rank,
    attention_reasons,
    changed_count,
    is_unavailable,
    needs_attention,
    state_color,
)
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import HISTORY_DAYS
from breezy_trace.ui.visuals import CHECK, heat_level, sparkline


class LobbyView:
    """The home screen body (``_home``)."""

    def _checklist(self, totals: dict[str, int]) -> list[tuple[bool, str, str]] | None:
        """The get-started rows, or None when dismissed or already complete."""
        if load_settings().get("checklist_dismissed") == "on":
            return None
        items = [
            (True, "Add a project", "o · n · c"),
            (totals["notes"] > 0, "Write your first note", "n inside a project"),
            (
                totals["open_tasks"] + totals["done_tasks"] > 0,
                "Add a task",
                "t · x when done",
            ),
            (totals["decisions"] > 0, "Record a decision", "d"),
            (
                any_connected(),
                "Let an AI assistant see your projects",
                ": → Connect an AI assistant",
            ),
        ]
        if all(done for done, _label, _how in items):
            return None
        return items

    def _home(self) -> Text:
        projects = self.registry.list_projects()
        warnings = [
            (project, reason)
            for project in projects
            if (reason := project_root_reason(Path(project.path))) is not None
        ]
        out = Text()
        if not projects:
            out.append("Welcome to Breezy Trace\n", style=f"bold {PALETTE['text']}")
            out.append(
                "Project memory for the terminal: notes, tasks, decisions and Git state,\n"
                "kept per project and stored only on this machine.\n",
                style=PALETTE["muted"],
            )
            if self.unregistered_root is not None:
                out.append(
                    "This folder is a Git repository that is not in Breezy Trace yet. "
                    "Press o to add it.\n",
                    style=PALETTE["dirty"],
                )
            _heading(out, "Get started")
            for key, meaning in (
                ("o", "add a repository that already exists on this machine"),
                ("n", "create a brand-new project (folder + empty Git repository)"),
                ("c", "clone a project from GitHub, GitLab or any Git URL"),
            ):
                out.append(f"{key}   ", style=f"bold {PALETTE['primary']}")
                out.append(f"{meaning}\n")
            out.append("breezy-trace register .", style=f"bold {PALETTE['primary']}")
            out.append("   or register the repository you are standing in, from your shell\n")
            out.append("?", style=f"bold {PALETTE['primary']}")
            out.append("   help: every key and manual feature\n")
            return out

        loaded = [(item, self._states[item.id]) for item in projects if item.id in self._states]
        attention = sorted(
            ((item, status) for item, status in loaded if needs_attention(status)),
            key=lambda pair: (attention_rank(pair[1]), pair[0].name.lower()),
        )
        out.append(f"{len(projects)} project{'s' if len(projects) != 1 else ''}", style="bold")
        if len(loaded) < len(projects):
            out.append("  ·  checking Git state…", style=PALETTE["muted"])
        elif attention:
            out.append(f"  ·  {len(attention)} need attention", style=PALETTE["dirty"])
        else:
            out.append("  ·  all clean", style=PALETTE["clean"])
        loaded_at = [
            self._state_loaded_at[pid] for pid in self._states if pid in self._state_loaded_at
        ]
        if loaded_at:
            stale = state_age_label(min(loaded_at), self._now())
            if stale is not None:
                out.append(f"  ·  {stale}", style=PALETTE["muted"])
        out.append("\n")
        if self.unregistered_root is not None:
            out.append(
                "This folder is a Git repository that is not in Breezy Trace yet. "
                "Press o to add it.\n",
                style=PALETTE["dirty"],
            )
        for project, reason in warnings:
            out.append(
                f"{project.name} is {reason}, not a project. Highlight it and press Delete "
                "to remove it from Breezy Trace; your files are not touched.\n",
                style=f"bold {PALETTE['dirty']}",
            )

        store = JournalStore(self.registry.db_path)
        totals = store.totals()
        checklist = self._checklist(totals)
        if checklist is not None:
            _heading(out, ui_copy.CHECKLIST_TITLE)
            for done, label, how in checklist:
                out.append(
                    f"{ui_copy.CHECKLIST_DONE if done else '○'} ",
                    style=PALETTE["clean"] if done else PALETTE["faint"],
                )
                out.append(
                    f"{label:<30}",
                    style=PALETTE["muted"] if done else PALETTE["text"],
                )
                out.append(f"{how}\n", style=PALETTE["faint"])
            out.append(f"{ui_copy.CHECKLIST_TIP}\n", style=PALETTE["muted"])
            out.append(f"{ui_copy.CHECKLIST_HIDE}\n", style=PALETTE["faint"])

        left_off = left_off_summaries(self.registry.db_path)
        picked: list[tuple] = []
        for item in build_lobby(self._lobby_items(), "recent", self._lobby_filter):
            left = left_off.get(item.project_id)
            if left is not None and (left.last_seen or left.last_note or left.open_tasks):
                picked.append((item, left))
            if len(picked) == 3:
                break
        if picked:
            _heading(out, "Pick up where you left off", "most recent first")
            for item, left in picked:
                status = self._states.get(item.project_id)
                out.append(
                    glyph("node") + " ",
                    style=state_color(status) if status is not None else PALETTE["faint"],
                )
                out.append(item.name, style=f"bold {PALETTE['text']}")
                label = left_off_label(left, self._now())
                if label:
                    out.append(f"   {label}\n", style=PALETTE["muted"])
                else:
                    out.append("\n")

        names = {item.id: item.name for item in projects}
        overall = lobby_metrics(
            {pid: days for pid, days in self._history.items() if pid in names},
            names,
            date.today(),
        )
        if overall is not None:
            _heading(out, "Metrics", "all projects")
            out.append(f"{'Commits 7d':<14}", style=PALETTE["muted"])
            out.append(f"{overall.commits_7d}", style=f"bold {PALETTE['text']}")
            if overall.trend is not None:
                arrow, color = (
                    ("↑", PALETTE["clean"])
                    if overall.trend > 0
                    else ("↓", PALETTE["dirty"])
                    if overall.trend < 0
                    else ("→", PALETTE["muted"])
                )
                out.append(f"  {arrow} {abs(overall.trend) * 100:.0f}% vs previous 7d", style=color)
            out.append("\n")
            _kv(out, "Commits 30d", f"{overall.commits_30d}")
            out.append(f"{'30 days':<14}", style=PALETTE["muted"])
            out.append(sparkline(overall.daily_total[-30:]) + "\n", style=PALETTE["primary"])
            _kv(
                out,
                "Active",
                f"{overall.active_projects} of {overall.tracked_projects} projects this week",
            )
            _kv(
                out,
                "Streak",
                f"{overall.streak} day{'s' if overall.streak != 1 else ''} (any project)",
            )
            if overall.best_weekday is not None:
                _kv(out, "Busiest day", WEEKDAY_NAMES[overall.best_weekday])
            if overall.stalest is not None and overall.stalest[1] >= 7:
                quiet = overall.stalest[1]
                shown = f"{quiet} days" if quiet < HISTORY_DAYS else f"{HISTORY_DAYS}+ days"
                _kv(out, "Quietest", f"{overall.stalest[0]} · {shown}")
            if loaded:
                dirty = sum(changed_count(s) > 0 for _p, s in loaded)
                behind = sum(s.behind > 0 for _p, s in loaded)
                unpushed = sum(s.ahead > 0 for _p, s in loaded)
                clean = sum(not needs_attention(s) and not is_unavailable(s) for _p, s in loaded)
                _kv(
                    out,
                    "Git state",
                    f"{dirty} dirty · {unpushed} unpushed · {behind} behind · {clean} clean",
                )
            _kv(
                out,
                "Journal",
                f"{totals['notes']} notes · {totals['open_tasks']} open tasks · "
                f"{totals['done_tasks']} done · {totals['decisions']} decisions",
            )

        if attention:
            _heading(out, "Needs attention")
            for item, status in attention:
                out.append(glyph("node") + " ", style=state_color(status))
                out.append(item.name, style=f"bold {PALETTE['text']}")
                out.append(f"   on {status.branch}", style=PALETTE["muted"])
                out.append(f"   {' · '.join(attention_reasons(status))}\n", style=PALETTE["muted"])

        open_total = store.count_open_tasks()
        if open_total:
            _heading(out, f"Open tasks ({open_total})", "across all projects")
            for row in store.recent_open_tasks(limit=6):
                out.append(glyph("node_open") + " ", style=PALETTE["dirty"])
                out.append(_clean(row["title"]))
                out.append(f"   {_clean(row['project_name'])}\n", style=PALETTE["muted"])

        ranked = [(item, self._history[item.id]) for item in projects if item.id in self._history]
        if ranked:
            weekly = {item.id: rebucket(days, 7) for item, days in ranked}
            peak = max((max(values) for values in weekly.values() if values), default=0)
            ranked.sort(key=lambda pair: (-sum(pair[1][-28:]), pair[0].name.lower()))
            _heading(out, "Activity", "12 weeks · commits per week")
            for item, days in ranked:
                name = item.name if len(item.name) <= 14 else item.name[:13] + "…"
                out.append(f"{name:<14} ", style=PALETTE["text"])
                for value in weekly[item.id]:
                    out.append("■ ", style=HEAT[heat_level(value, peak)])
                out.append(f" {sum(days)}\n", style=PALETTE["muted"])
            out.append("less ", style=PALETTE["faint"])
            for level in range(len(HEAT)):
                out.append("■ ", style=HEAT[level])
            out.append("more\n", style=PALETTE["faint"])
        out.append(
            f"\nState: ± changed files · ↑ unpushed commits · ↓ behind upstream · {CHECK} clean\n",
            style=PALETTE["faint"],
        )
        out.append(
            "Enter open · S sort · F filter · o add repo · n new · c clone · "
            "Delete remove · ? help\n",
            style=PALETTE["faint"],
        )
        return out
