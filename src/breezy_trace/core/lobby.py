"""Lobby v2 view model: sort/filter orders and where-you-left-off labels.

Pure functions and frozen dataclasses — no I/O, no widgets, no clock reads;
``now`` is passed in so everything is deterministic and unit-testable. Git
attention facts are computed by the caller (``ui.theme`` owns that logic) and
arrive here as plain ``attention``/``attention_rank`` fields.
"""

from dataclasses import dataclass
from datetime import datetime

from breezy_trace.core.time import format_when, parse_timestamp

SORT_ORDERS = ("recent", "name", "attention")
FILTERS = ("all", "attention")
STATE_TTL_SECONDS = 120.0


@dataclass(frozen=True)
class LeftOff:
    """Where a project was last left: newest visit, newest note, open tasks."""

    last_seen: str | None = None
    last_note: str | None = None
    open_tasks: int = 0


@dataclass(frozen=True)
class LobbyItem:
    """One project row's sortable facts; Git status stays in the UI layer."""

    project_id: str
    name: str
    last_seen: str | None = None
    registered_at: str | None = None
    attention: bool = False
    attention_rank: int = 0


def cycle_order(current: str, orders: tuple[str, ...]) -> str:
    """Advance ``current`` to the next order, wrapping around."""
    index = orders.index(current) if current in orders else 0
    return orders[(index + 1) % len(orders)]


def _seen_ts(item: LobbyItem) -> float:
    stamp = parse_timestamp(item.last_seen or item.registered_at)
    return stamp.timestamp() if stamp is not None else 0.0


def build_lobby(items: list[LobbyItem], sort: str = "recent", filt: str = "all") -> list[LobbyItem]:
    """Order and filter lobby rows; unknown sort/filter values fall back to defaults."""
    visible = [item for item in items if filt != "attention" or item.attention]
    if sort == "name":
        visible.sort(key=lambda item: item.name.lower())
    elif sort == "attention":
        visible.sort(key=lambda item: (not item.attention, item.attention_rank, item.name.lower()))
    else:
        visible.sort(key=lambda item: (-_seen_ts(item), item.name.lower()))
    return visible


def left_off_label(left: LeftOff | None, now: datetime) -> str:
    """One-line "where you left off" summary, e.g. ``2h ago · note 'X' · 3 tasks``."""
    if left is None:
        return ""
    parts: list[str] = []
    if left.last_seen:
        parts.append(f"last seen {format_when(left.last_seen, now)}")
    if left.last_note:
        note = left.last_note
        parts.append(f"note '{note if len(note) <= 40 else note[:39] + '…'}'")
    if left.open_tasks:
        noun = "task" if left.open_tasks == 1 else "tasks"
        parts.append(f"{left.open_tasks} open {noun}")
    return " · ".join(parts)


def state_age_label(loaded_at: datetime | None, now: datetime) -> str | None:
    """Staleness hint for cached Git state; ``None`` while the cache is fresh."""
    if loaded_at is None:
        return "Git state has not been checked yet"
    age = (now - loaded_at).total_seconds()
    if age < STATE_TTL_SECONDS:
        return None
    if age < 3600:
        return f"Git state checked {max(1, int(age // 60))} min ago · r to refresh"
    return f"Git state checked {int(age // 3600)} h ago · r to refresh"
