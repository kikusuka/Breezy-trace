"""Project overview (Resume) screen — Resume v2 per UX-SPEC 6.3.

The screen gathers service data into ``core.resume.ResumeInput``; the pure
``build_resume`` view model derives everything renderable, and this module only
styles it into the two-column hero layout: welcome-back / next-up / working tree
/ run-here on the left, the timeline preview on the right.
"""

from datetime import date
from pathlib import Path

from rich.text import Text

from breezy_trace.core.events import list_events
from breezy_trace.core.models import Project
from breezy_trace.core.resume import (
    OpenTask,
    ResumeInput,
    build_resume,
    timeline_row_from_event,
)
from breezy_trace.core.series import bucket_days
from breezy_trace.core.time import format_date, format_when, parse_timestamp
from breezy_trace.services.focus import active_focus
from breezy_trace.services.git import (
    changed_files,
    commit_activity,
    inspect_details,
    inspect_status,
    recent_commits,
)
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.metrics import since_digest
from breezy_trace.services.remotes import list_remotes, primary_remote
from breezy_trace.services.runners import detect_commands
from breezy_trace.services.visits import list_visits
from breezy_trace.ui.text import _clean, _heading, _segments_text
from breezy_trace.ui.theme import PALETTE, is_unavailable
from breezy_trace.ui.theme.glyphs import glyph
from breezy_trace.ui.views import HISTORY_DAYS


class OverviewView:
    """The project page landing view (``_overview``)."""

    def _overview(self, project: Project) -> Text:
        path = Path(project.path)
        status = inspect_status(path)
        daily = bucket_days(commit_activity(path, HISTORY_DAYS), HISTORY_DAYS, date.today())
        self._overview_state[project.id] = (status, daily)
        details = inspect_details(path)
        commits = recent_commits(path, limit=8)
        store = JournalStore(self.registry.db_path)
        notes = store.list_entries(project, limit=1)
        pinned_notes = store.list_entries(project, limit=1, pinned=True)
        open_tasks = [row for row in store.list_tasks(project) if row["status"] == "open"]
        visits = list_visits(project.id, limit=5, db_path=self.registry.db_path)
        events = list_events(project.id, limit=8, db_path=self.registry.db_path)
        focus_row = active_focus(db_path=self.registry.db_path)
        focus_here = focus_row is not None and focus_row["project_id"] == project.id

        previous = next((row for row in visits if row["closed_at_utc"] is not None), None)
        since = parse_timestamp(previous["opened_at_utc"]) if previous is not None else None
        digest = since_digest(path, since) if since is not None else None

        git_ok = not is_unavailable(status)
        changes: list[tuple[str, str]] = []
        changes_total = 0
        if git_ok:
            changes_total, changes = changed_files(path, limit=8)
        runnable = detect_commands(path)
        remote = primary_remote(list_remotes(path)) if git_ok else None

        data = ResumeInput(
            name=project.name,
            path=project.path,
            remote_label=remote.label if remote is not None else None,
            status=status if git_ok else None,
            previous_visit_opened=(previous["opened_at_utc"] if previous is not None else None),
            previous_visit_closed=(previous["closed_at_utc"] if previous is not None else None),
            last_note_title=notes[0]["title"] if notes else None,
            last_note_body=notes[0]["body"] if notes else None,
            pinned_note_title=pinned_notes[0]["title"] if pinned_notes else None,
            since_commits=digest.total_commits if digest else 0,
            since_files=digest.files if digest else 0,
            since_added=digest.added if digest else 0,
            since_deleted=digest.deleted if digest else 0,
            open_tasks=[
                OpenTask(
                    title=row["title"],
                    created_at=row["created_at"],
                    priority=row["priority"],
                    due=row["due"],
                )
                for row in open_tasks
            ],
            focus_started=focus_row["started_at_utc"] if focus_here else None,
            focus_intent=focus_row["intent"] if focus_here else None,
            events=[timeline_row_from_event(row) for row in events],
            changes=changes,
            changes_total=changes_total,
            staged=status.staged if git_ok else 0,
            modified=status.modified if git_ok else 0,
            untracked=status.untracked if git_ok else 0,
            conflicts=int(details.get("conflicts", 0)) if git_ok else 0,
            stashes=int(details.get("stashes", 0)) if git_ok else 0,
            commands=[(item.label, item.source) for item in runnable[:6]],
        )
        vm = build_resume(data, self._now())
        return self._render_resume(vm, commits)

    # ------------------------------------------------------------ rendering

    def _render_resume(self, vm, commits) -> Text:
        header = Text()
        if vm.status is not None:
            header.append(f"{vm.name}   ", style=f"bold {PALETTE['text']}")
            header.append(f"{vm.status.branch}  ", style=f"bold {PALETTE['text']}")
            header.append_text(_segments_text(vm.status))
        else:
            header.append(vm.name, style=f"bold {PALETTE['text']}")
        header.append("\n")
        header.append(vm.path, style=PALETTE["faint"])
        if vm.remote_label is not None:
            header.append("  ·  ", style=PALETTE["faint"])
            header.append(vm.remote_label, style=f"bold {PALETTE['primary']}")
            header.append("   press w to open it", style=PALETTE["faint"])
        else:
            header.append("  ·  Local only", style=PALETTE["muted"])
        header.append("\n")

        out = Text()
        if vm.focus is not None:
            out.append(glyph("node") + " ", style=PALETTE["primary"])
            out.append(vm.focus + "\n", style=PALETTE["text"])
            out.append("Press f to end the session.\n", style=PALETTE["faint"])
            out.append("\n")
        self._welcome_back(out, vm)
        self._next_up(out, vm)
        self._working_tree(out, vm)
        self._run_here(out, vm)

        side = Text()
        self._timeline(side, vm)
        self._recent_commits(side, commits)

        out.rstrip()
        side.rstrip()
        self._parts["overview"] = (header, out, side)
        return self._columns_renderable("overview")

    def _welcome_back(self, out: Text, vm) -> None:
        if vm.first_visit:
            _heading(out, "Welcome back")
            out.append(
                "First time in this project. Press n to leave a note.\n",
                style=PALETTE["muted"],
            )
            return
        wb = vm.welcome_back
        assert wb is not None
        _heading(out, "Welcome back", "where you left off")
        line = f"You were last here {wb.last_seen}"
        if wb.duration is not None:
            line += f", for {wb.duration}"
        out.append(line + "\n", style=PALETTE["text"])
        if wb.note_title is not None:
            out.append(f'You left this note: "{_clean(wb.note_title)}"\n')
            if wb.note_snippet is not None:
                out.append(f"  {_clean(wb.note_snippet)}\n", style=PALETTE["muted"])
        parts: list[str] = []
        if wb.commits:
            noun = "commit" if wb.commits == 1 else "commits"
            parts.append(f"{wb.commits} {noun}")
        if wb.files_changed:
            noun = "file" if wb.files_changed == 1 else "files"
            parts.append(f"{wb.files_changed} {noun} changed")
        if wb.lines_added or wb.lines_deleted:
            parts.append(f"+{wb.lines_added} -{wb.lines_deleted}")
        if parts:
            out.append("Since then: " + " · ".join(parts) + "\n", style=PALETTE["muted"])
        else:
            out.append("Nothing new in Git since then.\n", style=PALETTE["muted"])

    def _next_up(self, out: Text, vm) -> None:
        _heading(out, "Next up", "at most 3 · why each")
        if not vm.next_up:
            out.append(
                "Nothing queued · press t to add a task or n for a note\n",
                style=PALETTE["muted"],
            )
            return
        for item in vm.next_up:
            out.append(glyph("node_open") + " ", style=PALETTE["dirty"])
            out.append(_clean(item.title) + "\n", style=PALETTE["text"])
            out.append(f"  why: {_clean(item.why)}\n", style=PALETTE["faint"])

    def _working_tree(self, out: Text, vm) -> None:
        _heading(out, "Working tree")
        if vm.status is None:
            out.append("Git is unavailable for this folder.\n", style=PALETTE["danger"])
            out.append("Press r to try again.\n", style=PALETTE["faint"])
            return
        out.append(vm.status.branch, style=f"bold {PALETTE['text']}")
        out.append("  ")
        out.append_text(_segments_text(vm.status))
        out.append(
            f"\n{vm.staged} staged · {vm.modified} modified · {vm.untracked} untracked\n",
            style=PALETTE["muted"],
        )
        if vm.conflicts:
            out.append(f"{vm.conflicts} merge conflicts\n", style=f"bold {PALETTE['danger']}")
        if vm.stashes:
            out.append(f"{vm.stashes} stashes\n", style=PALETTE["muted"])
        letter_colors = {
            "A": PALETTE["clean"],
            "M": PALETTE["dirty"],
            "D": PALETTE["danger"],
            "R": PALETTE["primary"],
            "U": PALETTE["danger"],
            "?": PALETTE["faint"],
        }
        for letter, name in vm.changes:
            out.append(f"{letter}  ", style=f"bold {letter_colors.get(letter, PALETTE['text'])}")
            shown = name if len(name) <= 46 else "…" + name[-45:]
            out.append(f"{_clean(shown)}\n")
        if vm.changes_total > len(vm.changes):
            out.append(
                f"+{vm.changes_total - len(vm.changes)} more files\n", style=PALETTE["muted"]
            )

    def _run_here(self, out: Text, vm) -> None:
        if not vm.commands:
            return
        _heading(out, "Run here", "press R to run one")
        for label, source in vm.commands:
            out.append(f"{label:<20}", style=PALETTE["text"])
            out.append(f"{source}\n", style=PALETTE["faint"])

    def _timeline(self, side: Text, vm) -> None:
        _heading(side, "Timeline", "what happened, newest first")
        if not vm.timeline:
            side.append("Nothing recorded yet.\n", style=PALETTE["muted"])
            return
        for entry in vm.timeline:
            when = format_when(entry.when, self._now()) if entry.when is not None else "—"
            side.append(f"{when} ", style=PALETTE["faint"])
            side.append(glyph(entry.glyph) + " ", style=PALETTE["primary"])
            side.append(f"{entry.kind:<9}", style=PALETTE["muted"])
            title = _clean(entry.title)
            if entry.detail:
                title += " — " + _clean(entry.detail)
            budget = 58 - len(when) - len(entry.kind) - 4
            if len(title) > budget:
                title = title[: budget - 1] + "…"
            side.append(title)
            side.append(f"  · {entry.badge}\n", style=PALETTE["faint"])

    def _recent_commits(self, side: Text, commits) -> None:
        if not commits:
            return
        _heading(side, "Recent commits")
        for item in commits:
            side.append(f"{item['sha']}  ", style=PALETTE["primary"])
            side.append(f"{format_date(item['date'])}  ", style=PALETTE["faint"])
            side.append(f"{item['subject']}\n")
