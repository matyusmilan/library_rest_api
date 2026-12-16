"""Unit tests for UTCDateTime: timestamps are timezone-aware UTC on both sides of the database."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.models.types import UTCDateTime

PLUS_TWO = timezone(timedelta(hours=2))
column_type = UTCDateTime()


def test_bind_converts_an_aware_value_to_utc():
    local = datetime(2026, 5, 1, 12, 0, tzinfo=PLUS_TWO)

    stored = column_type.process_bind_param(local, dialect=None)

    assert stored == datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    assert stored.utcoffset() == timedelta(0)


def test_bind_rejects_a_naive_value():
    with pytest.raises(ValueError, match=r"^Naive datetime: pass a timezone-aware value\.$"):
        column_type.process_bind_param(datetime(2026, 5, 1, 12, 0), dialect=None)


def test_result_marks_a_naive_value_as_utc():
    # SQLite returns the stored UTC wall clock without any zone.
    read = column_type.process_result_value(datetime(2026, 5, 1, 10, 0), dialect=None)

    assert read == datetime(2026, 5, 1, 10, 0, tzinfo=UTC)


def test_result_converts_an_aware_value_to_utc():
    # A database with real time zones (for example PostgreSQL) may return another offset.
    read = column_type.process_result_value(
        datetime(2026, 5, 1, 12, 0, tzinfo=PLUS_TWO), dialect=None
    )

    assert read == datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    assert read.utcoffset() == timedelta(0)


def test_none_passes_through_both_ways():
    assert column_type.process_bind_param(None, dialect=None) is None
    assert column_type.process_result_value(None, dialect=None) is None
