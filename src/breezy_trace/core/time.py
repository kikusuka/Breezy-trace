"""UTC storage and local display for every timestamp Breezy Trace keeps.

Storage rule (ADR-003): timestamps are stored as timezone-aware UTC ISO-8601
strings. Display rule: show the user's local zone as relative plus absolute
time ("3 days ago · Tue 14:20"). Detail views always show the full local ISO
time and the UTC instant.

``format_when`` never depends on the wall clock unless ``now`` is omitted, so
callers (and tests) can pass a fixed reference time.
"""

from datetime import UTC, date, datetime, tzinfo

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

#: Within this many days an event still gets "N days ago · Tue 14:20".
RELATIVE_DAYS = 6


def utc_now() -> datetime:
    """The current instant as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def local_zone() -> tzinfo:
    """The timezone the user is working in right now."""
    return datetime.now().astimezone().tzinfo


def parse_timestamp(value: str | datetime | date | None) -> datetime | None:
    """Parse a stored timestamp into an aware UTC datetime.

    Accepts ISO-8601 strings (naive values are treated as UTC, matching every
    timestamp Trace has ever written), ``datetime`` and ``date`` objects.
    Returns ``None`` for missing or unparseable input instead of raising, so
    display code can degrade gracefully.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _clock(value: str | datetime | None) -> datetime:
    parsed = parse_timestamp(value)
    return parsed if parsed is not None else utc_now()


def _plural(count: int, unit: str) -> str:
    return f"{count} {unit}{'' if count == 1 else 's'}"


def _date_only(local: datetime, reference: datetime) -> str:
    """Date label: "12 Oct" inside the reference year, "12 Oct 2025" otherwise."""
    text = f"{local.day} {_MONTHS[local.month - 1]}"
    return text if local.year == reference.year else f"{text} {local.year}"


def format_when(
    ts: str | datetime | date | None,
    now: str | datetime | None = None,
    tz: tzinfo | None = None,
) -> str:
    """Relative-plus-absolute local time for ``ts`` (see docs/adr/003).

    Past: "just now", "12 min ago", "3 hours ago", "yesterday 14:20",
    "3 days ago · Tue 14:20", then "12 Oct" / "12 Oct 2025".
    Future mirrors the relative forms ("in 5 min") and falls back to the
    absolute date beyond a day. Unparseable input yields "unknown time".
    """
    moment = parse_timestamp(ts)
    if moment is None:
        return "unknown time"
    zone = tz if tz is not None else local_zone()
    reference = _clock(now)
    local = moment.astimezone(zone)
    ref_local = reference.astimezone(zone)
    delta = reference - moment
    seconds = delta.total_seconds()

    if seconds < 0:
        ahead = -seconds
        if ahead < 60:
            return "just now"
        minutes = int(ahead // 60)
        if minutes < 60:
            return f"in {minutes} min"
        hours = minutes // 60
        if hours < 24:
            return f"in {_plural(hours, 'hour')}"
        return _date_only(local, ref_local)

    if seconds < 60:
        return "just now"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    days = (ref_local.date() - local.date()).days
    if days <= 0:
        return f"{_plural(hours, 'hour')} ago"
    if days == 1:
        return f"yesterday {local:%H:%M}"
    if days <= RELATIVE_DAYS:
        return f"{days} days ago · {_WEEKDAYS[local.weekday()]} {local:%H:%M}"
    return _date_only(local, ref_local)


def format_detail(ts: str | datetime | date | None) -> str:
    """Full local ISO time plus the UTC instant, for tooltips and details."""
    moment = parse_timestamp(ts)
    if moment is None:
        return "unknown time"
    local = moment.astimezone()
    utc = moment.astimezone(UTC)
    return f"{local.isoformat(timespec='seconds')} local · {utc:%Y-%m-%d %H:%M:%S} UTC"


def format_date(value: str | datetime | date | None) -> str:
    """Calendar date for day-precision values: "5 Jan 2024".

    ``date`` inputs are shown as written (no timezone shift); ``datetime``
    inputs are shown in the local zone first.
    """
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            try:
                parsed = date.fromisoformat(text)
            except ValueError:
                return "unknown date"
        value = parsed
    if isinstance(value, datetime):
        day = value.astimezone(local_zone()).date() if value.tzinfo else value.date()
    elif isinstance(value, date):
        day = value
    else:
        return "unknown date"
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def iso_utc(value: datetime) -> str:
    """Store ``value`` as a timezone-aware UTC ISO-8601 string."""
    return value.astimezone(UTC).isoformat()


def seconds_since(ts: str | datetime | date | None, now: datetime | None = None) -> float:
    """Elapsed seconds from ``ts`` to ``now`` (negative for the future)."""
    moment = parse_timestamp(ts)
    if moment is None:
        raise ValueError("Cannot measure a missing timestamp.")
    return (_clock(now) - moment).total_seconds()
