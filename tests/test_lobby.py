"""Unit tests for the Lobby v2 view model (core/lobby.py) and read model (services/lobby.py)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from breezy_trace.core.database import connect
from breezy_trace.core.lobby import (
    FILTERS,
    SORT_ORDERS,
    STATE_TTL_SECONDS,
    LeftOff,
    LobbyItem,
    build_lobby,
    cycle_order,
    left_off_label,
    state_age_label,
)
from breezy_trace.services.lobby import left_off_summaries

NOW = datetime(2026, 2, 10, 12, 0, tzinfo=UTC)


def _item(pid: str, name: str, **over) -> LobbyItem:
    kwargs = {"project_id": pid, "name": name}
    kwargs.update(over)
    return LobbyItem(**kwargs)


def test_cycle_order_wraps():
    assert cycle_order("recent", SORT_ORDERS) == "name"
    assert cycle_order("attention", SORT_ORDERS) == "recent"
    assert cycle_order("all", FILTERS) == "attention"
    assert cycle_order("bogus", SORT_ORDERS) == "name"


def test_build_lobby_recent_sorts_by_last_seen():
    items = [
        _item("a", "alpha", last_seen="2026-02-01T00:00:00+00:00"),
        _item("b", "bravo", last_seen="2026-02-09T00:00:00+00:00"),
        _item("c", "charlie"),  # never seen -> oldest
    ]
    ordered = build_lobby(items, "recent")
    assert [i.project_id for i in ordered] == ["b", "a", "c"]


def test_build_lobby_name_sorts_alphabetically():
    items = [_item("b", "bravo"), _item("a", "Alpha"), _item("c", "charlie")]
    ordered = build_lobby(items, "name")
    assert [i.name for i in ordered] == ["Alpha", "bravo", "charlie"]


def test_build_lobby_attention_puts_needing_attention_first():
    items = [
        _item("clean", "aaa", attention=False, attention_rank=0),
        _item("dirty", "zzz", attention=True, attention_rank=1),
        _item("behind", "mmm", attention=True, attention_rank=0),
    ]
    ordered = build_lobby(items, "attention")
    assert [i.project_id for i in ordered] == ["behind", "dirty", "clean"]


def test_build_lobby_filter_attention_hides_clean_projects():
    items = [
        _item("a", "alpha", attention=True, attention_rank=1),
        _item("b", "bravo", attention=False),
    ]
    ordered = build_lobby(items, "recent", "attention")
    assert [i.project_id for i in ordered] == ["a"]
    assert len(build_lobby(items, "recent", "all")) == 2


def test_build_lobby_unknown_values_fall_back():
    items = [_item("a", "alpha", last_seen="2026-02-09T00:00:00+00:00"), _item("b", "bravo")]
    ordered = build_lobby(items, "bogus", "bogus")
    assert [i.project_id for i in ordered] == ["a", "b"]  # recent order


def test_left_off_label_empty_and_full():
    assert left_off_label(None, NOW) == ""
    assert left_off_label(LeftOff(), NOW) == ""
    label = left_off_label(
        LeftOff(last_seen="2026-02-09T09:00:00+00:00", last_note="Chose SQLite", open_tasks=3),
        NOW,
    )
    assert "last seen" in label
    assert "note 'Chose SQLite'" in label
    assert "3 open tasks" in label


def test_left_off_label_truncates_long_note_titles():
    label = left_off_label(LeftOff(last_note="x" * 100), NOW)
    assert "…" in label and len(label) < 70


def test_left_off_label_singular_task():
    label = left_off_label(LeftOff(open_tasks=1), NOW)
    assert "1 open task" in label and "tasks" not in label


def test_state_age_label_fresh_is_none():
    assert state_age_label(NOW, NOW) is None
    assert state_age_label(NOW - timedelta(seconds=STATE_TTL_SECONDS - 1), NOW) is None


def test_state_age_label_stale_minutes_and_hours():
    stale = state_age_label(NOW - timedelta(minutes=5), NOW)
    assert stale is not None and "5 min ago" in stale and "r to refresh" in stale
    old = state_age_label(NOW - timedelta(hours=3), NOW)
    assert old is not None and "3 h ago" in old


def test_state_age_label_never_loaded():
    label = state_age_label(None, NOW)
    assert label is not None and "not been checked" in label


# ------------------------------------------------------------- services/lobby


def _register(db: Path, project_id: str) -> None:
    with connect(db) as connection, connection:
        connection.execute(
            "INSERT INTO projects (id, name, path, registered_at) VALUES (?, ?, ?, ?)",
            (project_id, project_id, f"/tmp/{project_id}", "2026-01-01T00:00:00+00:00"),
        )


def test_left_off_summaries_empty_db(tmp_path: Path) -> None:
    db = tmp_path / "trace.sqlite3"
    _register(db, "p1")
    assert left_off_summaries(db) == {}


def test_left_off_summaries_combines_visits_notes_tasks(tmp_path: Path) -> None:
    from breezy_trace.services import visits
    from breezy_trace.services.journal import JournalStore

    db = tmp_path / "trace.sqlite3"
    _register(db, "p1")
    _register(db, "p2")

    visits.begin_visit("p1", "2026-02-09T09:00:00+00:00", db_path=db)
    store = JournalStore(db)
    from breezy_trace.core.models import Project

    project = Project(id="p1", name="p1", path="/tmp/p1", registered_at="2026-01-01T00:00:00+00:00")
    store.add_note(project, "First note", "body")
    store.add_note(project, "Newest note", "body")
    store.add_task(project, "open one")
    done_id = store.add_task(project, "done one")
    store.complete_task(project, done_id)

    summaries = left_off_summaries(db)
    p1 = summaries["p1"]
    assert p1.last_seen == "2026-02-09T09:00:00+00:00"
    assert p1.last_note == "Newest note"
    assert p1.open_tasks == 1
    assert "p2" not in summaries
