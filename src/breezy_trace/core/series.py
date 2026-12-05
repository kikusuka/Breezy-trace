"""Pure helpers for turning dated counts into fixed-length series."""

from collections.abc import Sequence
from datetime import date, timedelta


def bucket_days(counts: dict[date, int], days: int, today: date) -> list[int]:
    """Daily counts, oldest first, ending on ``today``."""
    return [counts.get(today - timedelta(days=days - 1 - index), 0) for index in range(days)]


def rebucket(values: Sequence[int], size: int) -> list[int]:
    """Sum fixed-size groups, aligned to the newest value (leftovers at the old end drop)."""
    if size <= 0:
        raise ValueError("Bucket size must be positive.")
    groups = len(values) // size
    tail = list(values)[len(values) - groups * size :]
    return [sum(tail[index * size : (index + 1) * size]) for index in range(groups)]
