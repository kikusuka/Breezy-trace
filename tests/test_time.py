"""Tests for breezy_trace.core.time: UTC storage helpers and local display."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from breezy_trace.core import time as core_time

UTC_PLUS2 = timezone(timedelta(hours=2), name="UTC+2")
UTC_MINUS5 = timezone(timedelta(hours=-5), name="UTC-5")

# A fixed Friday: 2026-12-04 12:00 UTC.
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _ts(text: str) -> str:
    return text


class TestParseTimestamp:
    def test_none_and_empty(self) -> None:
        assert core_time.parse_timestamp(None) is None
        assert core_time.parse_timestamp("") is None
        assert core_time.parse_timestamp("   ") is None

    def test_unparseable(self) -> None:
        assert core_time.parse_timestamp("nonsense") is None
        assert core_time.parse_timestamp("12/04/2026") is None

    def test_naive_is_utc(self) -> None:
        parsed = core_time.parse_timestamp("2026-12-04T10:30:00")
        assert parsed == datetime(2026, 12, 4, 10, 30, tzinfo=UTC)

    def test_aware_is_converted_to_utc(self) -> None:
        parsed = core_time.parse_timestamp("2026-12-04T14:30:00+02:00")
        assert parsed == datetime(2026, 12, 4, 12, 30, tzinfo=UTC)

    def test_datetime_and_date_inputs(self) -> None:
        aware = datetime(2026, 12, 4, 13, 0, tzinfo=UTC_PLUS2)
        assert core_time.parse_timestamp(aware) == datetime(2026, 12, 4, 11, 0, tzinfo=UTC)
        assert core_time.parse_timestamp(date(2026, 12, 4)) == datetime(2026, 12, 4, tzinfo=UTC)


class TestFormatWhen:
    def test_just_now(self) -> None:
        assert core_time.format_when(NOW - timedelta(seconds=30), NOW, UTC) == "just now"
        assert core_time.format_when(NOW + timedelta(seconds=30), NOW, UTC) == "just now"

    def test_minutes(self) -> None:
        assert core_time.format_when(NOW - timedelta(minutes=12), NOW, UTC) == "12 min ago"
        assert core_time.format_when(NOW - timedelta(minutes=1), NOW, UTC) == "1 min ago"
        assert core_time.format_when(NOW + timedelta(minutes=5), NOW, UTC) == "in 5 min"

    def test_hours_same_day(self) -> None:
        assert core_time.format_when(NOW - timedelta(hours=3), NOW, UTC) == "3 hours ago"
        assert core_time.format_when(NOW - timedelta(hours=1), NOW, UTC) == "1 hour ago"
        assert core_time.format_when(NOW + timedelta(hours=3), NOW, UTC) == "in 3 hours"

    def test_across_midnight_is_not_hours(self) -> None:
        # 00:30 local, event at 23:50 the previous day: 40 minutes ago, not "yesterday".
        now = datetime(2026, 12, 4, 22, 30, tzinfo=UTC)  # 00:30 next day in UTC+2
        ts = "2026-12-04T21:50:00+00:00"  # 23:50 local previous evening
        assert core_time.format_when(ts, now, UTC_PLUS2) == "40 min ago"

    def test_yesterday(self) -> None:
        ts = datetime(2026, 12, 3, 14, 20, tzinfo=UTC)
        assert core_time.format_when(ts, NOW, UTC) == "yesterday 14:20"

    def test_days_ago_with_weekday(self) -> None:
        # 2026-12-01 is a Tuesday.
        ts = datetime(2026, 12, 1, 14, 20, tzinfo=UTC)
        assert core_time.format_when(ts, NOW, UTC) == "3 days ago · Tue 14:20"
        edge = datetime(2026, 11, 28, 9, 5, tzinfo=UTC)  # 6 days ago, Saturday
        assert core_time.format_when(edge, NOW, UTC) == "6 days ago · Sat 09:05"

    def test_date_only_same_year(self) -> None:
        ts = datetime(2026, 11, 24, 8, 0, tzinfo=UTC)  # 10 days ago
        assert core_time.format_when(ts, NOW, UTC) == "24 Nov"

    def test_date_only_other_year(self) -> None:
        ts = datetime(2025, 1, 5, 8, 0, tzinfo=UTC)
        assert core_time.format_when(ts, NOW, UTC) == "5 Jan 2025"

    def test_future_beyond_a_day_is_date_only(self) -> None:
        ts = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
        assert core_time.format_when(ts, NOW, UTC) == "8 Dec"

    def test_display_zone_changes_the_label(self) -> None:
        # Same instant, different zones: 14:20 UTC is 16:20 in UTC+2.
        ts = "2026-12-03T14:20:00+00:00"
        assert core_time.format_when(ts, NOW, UTC_PLUS2) == "yesterday 16:20"
        assert core_time.format_when(ts, NOW, UTC_MINUS5) == "yesterday 09:20"

    def test_naive_and_iso_string_inputs(self) -> None:
        assert core_time.format_when("2026-12-04T11:55:00", NOW, UTC) == "5 min ago"

    def test_unparseable(self) -> None:
        assert core_time.format_when("nonsense", NOW, UTC) == "unknown time"
        assert core_time.format_when(None, NOW, UTC) == "unknown time"

    def test_now_defaults_to_real_clock(self) -> None:
        # No `now`: uses the real current time; a timestamp from 2020 is old.
        assert core_time.format_when("2020-01-01T00:00:00+00:00") != "just now"


class TestFormatDetail:
    def test_shows_local_and_utc(self) -> None:
        text = core_time.format_detail("2026-12-04T14:20:00+02:00")
        assert "local" in text and "UTC" in text
        assert text.endswith("2026-12-04 12:20:00 UTC")
        assert "+" in text.split(" local")[0]  # local ISO carries its offset

    def test_unknown(self) -> None:
        assert core_time.format_detail(None) == "unknown time"
        assert core_time.format_detail("junk") == "unknown time"


class TestFormatDate:
    def test_date_keeps_written_day(self) -> None:
        assert core_time.format_date(date(2026, 1, 5)) == "5 Jan 2026"

    def test_iso_string(self) -> None:
        assert core_time.format_date("2026-11-24") == "24 Nov 2026"
        assert core_time.format_date("2026-11-24T08:00:00+00:00") == "24 Nov 2026"

    def test_unknown(self) -> None:
        assert core_time.format_date(None) == "unknown date"
        assert core_time.format_date("junk") == "unknown date"


class TestStorageHelpers:
    def test_utc_now_is_aware_utc(self) -> None:
        now = core_time.utc_now()
        assert now.tzinfo is not None and now.utcoffset() == timedelta(0)

    def test_iso_utc(self) -> None:
        value = datetime(2026, 12, 4, 14, 20, tzinfo=UTC_PLUS2)
        assert core_time.iso_utc(value) == "2026-12-04T12:20:00+00:00"

    def test_seconds_since(self) -> None:
        assert core_time.seconds_since(NOW - timedelta(seconds=90), NOW) == 90
        with pytest.raises(ValueError):
            core_time.seconds_since(None, NOW)


try:
    from zoneinfo import ZoneInfo

    NEW_YORK = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001 - tzdata is not guaranteed on every platform
    NEW_YORK = None

needs_iana_tz = pytest.mark.skipif(NEW_YORK is None, reason="IANA timezone data unavailable")


@needs_iana_tz
def test_dst_spring_forward_uses_local_clock() -> None:
    """2026-03-08 is the US spring-forward day; local labels follow the zone, not UTC."""
    now = datetime(2026, 3, 9, 12, 0, tzinfo=UTC)  # Mon after the change
    # 2026-03-08 14:30 UTC = 10:30 EDT (UTC-4): the 07:00 UTC spring-forward
    # already happened, so the label must use the post-transition offset.
    ts = "2026-03-08T14:30:00+00:00"
    assert core_time.format_when(ts, now, NEW_YORK) == "yesterday 10:30"


@needs_iana_tz
def test_dst_fall_back_uses_local_clock() -> None:
    """2026-11-01 is the US fall-back day; ambiguous UTC hours map to local time."""
    now = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
    # 2026-11-01 06:30 UTC = 01:30 EST (UTC-5) after the fallback.
    ts = "2026-11-01T06:30:00+00:00"
    assert core_time.format_when(ts, now, NEW_YORK) == "yesterday 01:30"


@needs_iana_tz
def test_format_when_accepts_datetime_now() -> None:
    moment = datetime.now(NEW_YORK)
    assert core_time.format_when(moment, moment, NEW_YORK) == "just now"
