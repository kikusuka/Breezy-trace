"""Metrics tab: velocity, rhythm, churn, contributors, languages, hot files."""

import time
from datetime import date
from pathlib import Path

from rich.console import RenderableType
from rich.text import Text

from breezy_trace.core.models import Project
from breezy_trace.core.time import format_date, format_when
from breezy_trace.services.metrics import (
    WEEKDAY_NAMES,
    WEEKDAYS,
    RepoMetrics,
    collect_repo_metrics,
    describe_age,
)
from breezy_trace.ui.text import _clean, _heading, _human_bytes, _kv
from breezy_trace.ui.theme import CATEGORY, PALETTE
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import HISTORY_DAYS, METRICS_TTL_SECONDS
from breezy_trace.ui.visuals import bar, sparkline, stacked_cells


class MetricsView:
    """The metrics workspace (``_metrics_view`` and friends)."""

    def _metrics_view(self, project: Project) -> RenderableType:
        entry = self._metrics.get(project.id)
        fresh = entry is not None and time.monotonic() - entry[0] < METRICS_TTL_SECONDS
        if not fresh and project.id not in self._metrics_pending:
            self._metrics_pending.add(project.id)
            self.run_worker(
                lambda: self._load_metrics(project),
                thread=True,
                group="metrics",
                exit_on_error=False,
            )
        if entry is None:
            return Text("Computing metrics from Git history…", style=PALETTE["muted"])
        if entry[1] is None:
            return Text(
                "Metrics unavailable: this is not a Git repository, or Git could not run.",
                style=PALETTE["danger"],
            )
        return self._metrics_renderable(project, entry[1])

    def _load_metrics(self, project: Project) -> None:
        try:
            data = collect_repo_metrics(Path(project.path))
        except Exception:  # noqa: BLE001
            data = None
        try:
            self.call_from_thread(self._apply_metrics, project, data)
        except Exception:  # noqa: BLE001
            return

    def _apply_metrics(self, project: Project, data: RepoMetrics | None) -> None:
        self._metrics[project.id] = (time.monotonic(), data)
        self._metrics_pending.discard(project.id)
        if (
            self.current_view == "metrics"
            and self.active_project is not None
            and self.active_project.id == project.id
        ):
            self._render_view("metrics")

    def _metrics_renderable(self, project: Project, m: RepoMetrics) -> RenderableType:
        today = date.today()
        header = Text()
        header.append(project.name, style=f"bold {PALETTE['text']}")
        header.append("  metrics from local Git history · r to recompute\n", style=PALETTE["faint"])

        left = Text()
        _heading(left, "Overview")
        if m.first_commit is not None:
            _kv(
                left,
                "Age",
                f"{describe_age(m.first_commit, today)}  (since {format_date(m.first_commit)})",
            )
        _kv(left, "Commits", f"{m.total_commits:,} total")
        if m.last_commit is not None:
            _kv(left, "Last commit", format_when(m.last_commit, self._now()))
        _kv(left, "Tracked files", f"{m.tracked_files:,}  ·  {_human_bytes(m.tracked_bytes)}")
        _kv(left, "Refs", f"{m.heads} branches · {m.remotes} remote · {m.tags} tags")
        _kv(left, "Contributors", f"{m.contributors} in the last {HISTORY_DAYS} days")

        _heading(left, "Velocity")
        _kv(left, "7 days", f"{m.commits_7d} commits", PALETTE["primary"])
        _kv(left, "30 days", f"{m.commits_30d} commits")
        _kv(left, "84 days", f"{m.commits_84d} commits")
        _kv(left, "Active days", f"{m.active_days_30} of the last 30")
        _kv(
            left,
            "Streak",
            f"{m.streak_current} day{'s' if m.streak_current != 1 else ''} now · best {m.streak_longest}",
        )
        if m.active_days_30:
            _kv(left, "Pace", f"{m.commits_30d / m.active_days_30:.1f} commits per active day")
        left.append(f"{'12 weeks':<14}", style=PALETTE["muted"])
        left.append(sparkline(m.weekly), style=PALETTE["primary"])
        recent4, before4 = sum(m.weekly[-4:]), sum(m.weekly[-8:-4])
        if before4:
            change = (recent4 - before4) / before4 * 100
            arrow, color = (
                ("↑", PALETTE["clean"])
                if change > 0
                else ("↓", PALETTE["dirty"])
                if change < 0
                else ("→", PALETTE["muted"])
            )
            left.append(f"  {arrow} {abs(change):.0f}% vs prior 4 weeks", style=color)
        left.append("\n")

        _heading(left, "Churn", "last 30 days")
        _kv(left, "Added", f"+{m.lines_added:,} lines", PALETTE["clean"])
        _kv(left, "Removed", f"-{m.lines_deleted:,} lines", PALETTE["danger"])
        _kv(left, "Net", f"{m.lines_added - m.lines_deleted:+,} lines")
        _kv(left, "Files touched", f"{m.files_touched:,}")
        if m.commits_30d:
            _kv(
                left,
                "Per commit",
                f"{(m.lines_added + m.lines_deleted) / m.commits_30d:.0f} lines changed",
            )

        right = Text()
        _heading(right, "Rhythm", "when commits happen")
        peak_day = max(m.weekday) if m.weekday else 0
        for index, name in enumerate(WEEKDAYS):
            right.append(f"{name}  ", style=PALETTE["muted"])
            right.append(bar(m.weekday[index], peak_day, 16), style=PALETTE["primary"])
            right.append(f" {m.weekday[index]}\n", style=PALETTE["muted"])
        right.append("Hours  ", style=PALETTE["muted"])
        right.append(sparkline(m.hours) + "\n", style=PALETTE["primary"])
        labels = [" "] * 24
        for hour in (0, 6, 12, 18):
            labels[hour : hour + 2] = list(f"{hour:02d}")
        right.append("       " + "".join(labels) + "\n", style=PALETTE["faint"])
        if any(m.hours):
            busiest = max(range(24), key=m.hours.__getitem__)
            best_day = WEEKDAY_NAMES[max(range(7), key=m.weekday.__getitem__)]
            right.append(f"Peak: {best_day}s, around {busiest:02d}:00\n", style=PALETTE["muted"])

        _heading(right, "Contributors", f"last {HISTORY_DAYS} days")
        if m.authors:
            top = m.authors[0][1]
            for name, count in m.authors:
                shown = name if len(name) <= 18 else name[:17] + "…"
                right.append(f"{_clean(shown):<18} ", style=PALETTE["text"])
                right.append(bar(count, top, 10), style=PALETTE["primary"])
                right.append(f" {count}\n", style=PALETTE["muted"])
        else:
            right.append("No commits in this window.\n", style=PALETTE["muted"])

        _heading(right, "Languages", "by tracked file size")
        if m.languages:
            shown_langs = m.languages[:6]
            rest = sum(size for _name, size in m.languages[6:])
            items = shown_langs + ([("Other", rest)] if rest else [])
            total = sum(size for _name, size in items) or 1
            cells = stacked_cells([size for _name, size in items], 36)
            for index, count in enumerate(cells):
                right.append(glyph("block") * count, style=CATEGORY[index % len(CATEGORY)])
            right.append("\n")
            for index, (name, size) in enumerate(items):
                right.append(glyph("node") + " ", style=CATEGORY[index % len(CATEGORY)])
                right.append(f"{name:<12}", style=PALETTE["text"])
                right.append(f"{size / total * 100:5.1f}%  ", style=PALETTE["muted"])
                right.append(f"{_human_bytes(size)}\n", style=PALETTE["faint"])
        else:
            right.append("No recognised source files.\n", style=PALETTE["muted"])

        _heading(right, "Hot files", "most changed · 30 days")
        if m.hot:
            top = m.hot[0][1]
            for name, count in m.hot:
                shown = name if len(name) <= 26 else "…" + name[-25:]
                right.append(f"{shown:<26} ", style=PALETTE["text"])
                right.append(bar(count, top, 10), style=PALETTE["primary"])
                right.append(f" {count}\n", style=PALETTE["muted"])
        else:
            right.append("No changes in the last 30 days.\n", style=PALETTE["muted"])

        _heading(right, "TODO / FIXME", f"{m.todo_total} in tracked files")
        if m.todos:
            for name, line, text in m.todos:
                shown = name if len(name) <= 22 else "…" + name[-21:]
                right.append(f"{shown}:{line}  ", style=PALETTE["primary"])
                right.append(f"{_clean(text)[:48]}\n", style=PALETTE["text"])
            if m.todo_total > len(m.todos):
                right.append(
                    f"+{m.todo_total - len(m.todos)} more (git grep -n TODO)\n",
                    style=PALETTE["muted"],
                )
        else:
            right.append("None found.\n", style=PALETTE["muted"])
        if m.todo_total:
            right.append(
                "\nPress m to turn these into tasks (never duplicates).\n", style=PALETTE["faint"]
            )

        _heading(right, "Savings", "usage log · all figures estimated")
        right.append(self._savings_text(project))

        left.rstrip()
        right.rstrip()
        self._parts["metrics"] = (header, left, right)
        return self._columns_renderable("metrics")

    def _savings_text(self, project: Project) -> Text:
        """ADR-015 Insights section: estimated tokens avoided, honestly labelled."""
        out = Text()
        try:
            from breezy_trace.services import usage as usage_svc

            if not usage_svc.usage_enabled():
                out.append(
                    "Off — enable with: breezy-trace config usage_log on\n",
                    style=PALETTE["faint"],
                )
                return out
            data = usage_svc.stats(self.registry.db_path, project_id=project.id)
            if not data["row_count"]:
                out.append("No usage recorded for this project yet.\n", style=PALETTE["muted"])
                return out
            for label, key in (("Agents (MCP)", "agents"), ("You (CLI/TUI)", "humans")):
                agg = data[key]
                out.append(
                    f"{label}: {agg['calls']} calls · ~{agg['returned_tokens']:,} returned · "
                    f"~{agg['avoided_tokens_est']:,} est. avoided\n",
                    style=PALETTE["muted"],
                )
            out.append(data["method_note"] + "\n", style=PALETTE["faint"])
        except Exception:  # noqa: BLE001 - a stats failure must not break the view
            out.append("Usage stats unavailable.\n", style=PALETTE["faint"])
        return out
