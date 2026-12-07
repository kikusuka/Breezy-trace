"""Unit tests for the Resume v2 view model (core/resume.py)."""

from datetime import UTC, datetime

from breezy_trace.core.resume import OpenTask, ResumeInput, TimelineRow, build_resume

NOW = datetime(2026, 2, 10, 12, 0, tzinfo=UTC)


def _base(**over):
    kwargs = {
        "name": "demo",
        "path": "/tmp/demo",
        "previous_visit_opened": "2026-02-09T09:00:00+00:00",
        "previous_visit_closed": "2026-02-09T10:30:00+00:00",
    }
    kwargs.update(over)
    return ResumeInput(**kwargs)


def test_first_visit_state():
    vm = build_resume(_base(previous_visit_opened=None, previous_visit_closed=None), NOW)
    assert vm.first_visit is True
    assert vm.welcome_back is None
    assert vm.next_up == []


def test_welcome_back_last_seen_duration_and_stats():
    vm = build_resume(
        _base(
            last_note_title="fixed the bug",
            last_note_body="root cause was a race " * 20,
            since_commits=3,
            since_files=2,
            since_added=40,
            since_deleted=10,
        ),
        NOW,
    )
    wb = vm.welcome_back
    assert wb is not None
    assert wb.last_seen  # format_when relative to NOW, tz-dependent
    assert wb.duration == "1 hour"  # 09:00 -> 10:30 is 90 min -> "1 hour"
    assert wb.note_title == "fixed the bug"
    assert wb.note_snippet is not None and len(wb.note_snippet) <= 140
    assert wb.commits == 3 and wb.files_changed == 2
    assert wb.lines_added == 40 and wb.lines_deleted == 10


def test_welcome_back_open_visit_has_no_duration():
    vm = build_resume(_base(previous_visit_closed=None), NOW)
    assert vm.welcome_back is not None
    assert vm.welcome_back.duration is None


def test_next_up_oldest_open_tasks_limited_with_why():
    tasks = [OpenTask(f"task {i}", f"2026-02-0{i + 1}T00:00:00+00:00") for i in range(5)]
    vm = build_resume(_base(open_tasks=tasks), NOW)
    assert len(vm.next_up) == 3
    assert all(item.why.startswith("open task") for item in vm.next_up)
    assert all(item.hint for item in vm.next_up)


def test_next_up_surfaces_priority_and_due_reasons():
    tasks = [
        OpenTask("urgent", "2026-02-09T00:00:00+00:00", priority="high"),
        OpenTask("overdue", "2026-02-08T00:00:00+00:00", due="2026-02-09"),
        OpenTask("later", "2026-02-07T00:00:00+00:00", due="2026-03-01"),
    ]
    vm = build_resume(_base(open_tasks=tasks), NOW)
    # Overdue (normal) outranks high-priority undated; both outrank a
    # normal-priority future due date. The `why` strings carry the inputs.
    assert [item.title for item in vm.next_up] == ["overdue", "urgent", "later"]
    assert "overdue · due 2026-02-09" in vm.next_up[0].why
    assert "added" in vm.next_up[0].why
    assert "high priority" in vm.next_up[1].why
    assert "due 2026-03-01" in vm.next_up[2].why
    assert (
        "due today"
        in build_resume(
            _base(open_tasks=[OpenTask("t", "2026-02-09T00:00:00+00:00", due="2026-02-10")]), NOW
        )
        .next_up[0]
        .why
    )


def test_timeline_entries_carry_glyph_badge_and_done_flag():
    rows = [
        TimelineRow("2026-02-09T09:00:00+00:00", "note", "human:tui", "hello"),
        TimelineRow("2026-02-09T08:00:00+00:00", "task", "human:tui", "ship it", done=True),
        TimelineRow("2026-02-09T07:00:00+00:00", "decision", "agent:claude", "use sqlite"),
        TimelineRow("2026-02-09T06:00:00+00:00", "visit", "system", "opened"),
    ]
    vm = build_resume(_base(events=rows), NOW)
    assert [e.kind for e in vm.timeline] == ["note", "task", "decision", "visit"]
    assert vm.timeline[0].badge == "you"
    assert vm.timeline[1].glyph == "clean"  # done task upgrades glyph
    assert vm.timeline[2].badge == "agent:claude"  # unknown source falls back to raw


def test_timeline_bounded_to_preview_size():
    rows = [
        TimelineRow(f"2026-02-09T{i:02d}:00:00+00:00", "note", "human:tui", f"n{i}")
        for i in range(20)
    ]
    vm = build_resume(_base(events=rows), NOW)
    assert len(vm.timeline) == 8


def test_git_unavailable_leaves_status_none():
    vm = build_resume(_base(status=None), NOW)
    assert vm.status is None
    assert vm.name == "demo"


def test_remote_label_passthrough():
    vm = build_resume(_base(remote_label="origin · github.com/x/y"), NOW)
    assert vm.remote_label == "origin · github.com/x/y"


def test_working_tree_counts_passthrough():
    vm = build_resume(_base(staged=1, modified=2, untracked=3, conflicts=1, stashes=2), NOW)
    assert (vm.staged, vm.modified, vm.untracked) == (1, 2, 3)
    assert vm.conflicts == 1 and vm.stashes == 2


def test_commands_passthrough():
    vm = build_resume(
        _base(commands=[("pytest", "pyproject.toml"), ("breezy-trace", "entry point")]), NOW
    )
    assert vm.commands == [("pytest", "pyproject.toml"), ("breezy-trace", "entry point")]


def test_note_snippet_collapses_whitespace():
    vm = build_resume(_base(last_note_body="line one\n\n  line   two"), NOW)
    assert vm.welcome_back is not None
    assert vm.welcome_back.note_snippet == "line one line two"


def test_focus_label_shows_elapsed_and_intent():
    vm = build_resume(
        _base(
            focus_started="2026-02-10T11:30:00+00:00",
            focus_intent="polish the parser",
        ),
        NOW,
    )
    assert vm.focus == "In focus · 30 min — polish the parser"


def test_focus_label_without_session_is_none():
    assert build_resume(_base(), NOW).focus is None
    vm = build_resume(_base(focus_started=None, focus_intent="orphan"), NOW)
    assert vm.focus is None


def test_focus_label_just_started():
    vm = build_resume(_base(focus_started="2026-02-10T11:59:30+00:00"), NOW)
    assert vm.focus == "In focus · just started"


def test_next_up_merge_conflicts_outrank_everything():
    vm = build_resume(
        _base(
            conflicts=2,
            changes_total=5,
            open_tasks=[OpenTask("urgent", "2026-02-09T00:00:00+00:00", priority="high")],
        ),
        NOW,
    )
    assert vm.next_up[0].title == "2 merge conflicts to resolve"
    assert "unresolved merge conflicts" in vm.next_up[0].why
    # Conflicts suppress the generic uncommitted-changes suggestion.
    assert all("uncommitted" not in item.title for item in vm.next_up)


def test_next_up_uncommitted_changes_explained():
    vm = build_resume(_base(changes_total=4, staged=1, modified=2, untracked=1), NOW)
    assert vm.next_up[0].title == "4 uncommitted changes"
    assert "uncommitted work" in vm.next_up[0].why
    assert vm.next_up[0].hint == "4 Git"


def test_next_up_falls_back_to_status_counts_without_changes_total():
    vm = build_resume(_base(staged=0, modified=2, untracked=0), NOW)
    assert vm.next_up[0].title == "2 uncommitted changes"


def test_next_up_pinned_note_is_last_resort():
    tasks = [OpenTask(f"task {i}", "2026-02-09T00:00:00+00:00") for i in range(3)]
    vm = build_resume(_base(open_tasks=tasks, pinned_note_title="weekly rollup"), NOW)
    # Three equal-scored tasks fill the cap; the pinned note waits its turn.
    assert all(item.title != "weekly rollup" for item in vm.next_up)
    vm = build_resume(_base(open_tasks=tasks[:1], pinned_note_title="weekly rollup"), NOW)
    titles = [item.title for item in vm.next_up]
    assert titles[-1] == "weekly rollup"
    assert "pinned note" in vm.next_up[-1].why
    assert vm.next_up[-1].hint == "3 Journal"


def test_next_up_uncommitted_outranks_only_low_undated_tasks():
    tasks = [
        OpenTask("low", "2026-02-09T00:00:00+00:00", priority="low"),
        OpenTask("normal", "2026-02-09T00:00:00+00:00"),
    ]
    vm = build_resume(_base(open_tasks=tasks, changes_total=2), NOW)
    titles = [item.title for item in vm.next_up]
    # normal (300) > uncommitted (250) > low (100)
    assert titles == ["normal", "2 uncommitted changes", "low"]
