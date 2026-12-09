from datetime import datetime, timezone

import pytest

from trend import db
from trend.quota import QuotaExceeded, QuotaGuard, SEARCH_UNITS_FROM_MAIN


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


NOW = utc(2026, 12, 10, 15, 0)


def make(conn, now=NOW, **kw):
    return QuotaGuard(conn, now=lambda: now, **kw)


@pytest.fixture
def conn(tmp_path):
    return db.connect(str(tmp_path / "t.db"))


def test_spend_blocks_at_cap(conn):
    g = make(conn, unit_cap=3)
    for _ in range(3):
        g.spend("videos")
    with pytest.raises(QuotaExceeded):
        g.spend("videos")
    assert g.units_used() == 3
    assert g.remaining_units() == 0


def test_cap_survives_new_guard_same_day(conn):
    a = make(conn)
    for _ in range(2999):
        a.spend("videos")
    b = make(conn)
    b.spend("videos")
    with pytest.raises(QuotaExceeded):
        b.spend("videos")
    assert make(conn).units_used() == 3000


def test_new_pt_day_resets(conn):
    kst_midnight = utc(2026, 12, 10, 15, 0)   # KST 12-11 00:00 = PT 12-10 07:00
    kst_evening = utc(2026, 12, 11, 8, 30)    # KST 12-11 17:30 = PT 12-11 00:30
    a = make(conn, now=kst_midnight)
    assert a.quota_day() == "2026-12-10"
    a.spend("videos")
    b = make(conn, now=kst_evening)
    assert b.quota_day() == "2026-12-11"
    assert b.units_used() == 0
    assert a.units_used() == 1


def test_search_cap_and_bucket(conn):
    g = make(conn)
    for _ in range(80):
        g.spend("search")
    with pytest.raises(QuotaExceeded):
        g.spend("search")
    assert g.searches_used() == 80
    assert g.remaining_searches() == 0
    assert g.units_used() == SEARCH_UNITS_FROM_MAIN == 0


def test_spend_recorded_before_call(conn, tmp_path):
    g = make(conn)
    try:
        g.spend("videos")
        raise RuntimeError("api call failed")
    except RuntimeError:
        pass
    other = db.connect(str(tmp_path / "t.db"))
    assert make(other).units_used() == 1


def test_unknown_method_raises_keyerror_and_records_nothing(conn):
    g = make(conn)
    with pytest.raises(KeyError):
        g.spend("bogus")
    assert g.units_used() == 0


def test_clock_stepping_back_across_midnight_cannot_exceed_cap(conn):
    day_d = utc(2026, 12, 10, 15, 0)    # PT 12-10
    day_d1 = utc(2026, 12, 11, 15, 0)   # PT 12-11
    full = make(conn, now=day_d, unit_cap=3)
    for _ in range(3):
        full.spend("videos")
    times = iter([day_d1])
    flaky = QuotaGuard(conn, unit_cap=3, now=lambda: next(times, day_d))
    try:
        flaky.spend("videos")
    except QuotaExceeded:
        pass
    assert make(conn, now=day_d).units_used() <= 3
