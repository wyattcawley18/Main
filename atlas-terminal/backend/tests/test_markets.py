from datetime import datetime, timedelta, timezone

from app.core.markets import EXCHANGES, classify

NY = EXCHANGES["NY"]


def ny(y, m, d, hh, mm):
    from zoneinfo import ZoneInfo
    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)


def test_ny_open_closed_weekend_holiday():
    assert NY.is_open(ny(2026, 12, 1, 10, 0))
    assert not NY.is_open(ny(2026, 12, 1, 8, 0))
    assert not NY.is_open(ny(2026, 12, 5, 11, 0))      # Saturday
    assert not NY.is_open(ny(2026, 11, 26, 11, 0))     # Thanksgiving
    assert not NY.is_open(ny(2026, 11, 27, 13, 30))    # early close


def test_classify_realtime_delayed_eod():
    now = ny(2026, 12, 1, 11, 0)
    assert classify(now - timedelta(seconds=20), symbol="AAPL", now=now) == ("REAL-TIME", None)
    fr, dm = classify(now - timedelta(minutes=15), symbol="AAPL", now=now)
    assert fr == "DELAYED" and dm == 15
    closed = ny(2026, 12, 1, 20, 0)
    assert classify(ny(2026, 12, 1, 16, 0), symbol="AAPL", now=closed)[0] == "END-OF-DAY"
    assert classify(None, symbol="AAPL", now=closed)[0] == "END-OF-DAY"


def test_declared_delay_wins():
    now = ny(2026, 12, 1, 11, 0)
    assert classify(now, symbol="X", declared_delay_min=15, now=now) == ("DELAYED", 15)
