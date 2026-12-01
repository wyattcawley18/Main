"""Exchange trading sessions and freshness classification.

Session hours are a published schedule (not market data). NYSE holidays/early closes are listed
explicitly; LSE/TSE holidays are not modelled, which the UI states in the status tooltip.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .models import Freshness, Meta, iso, utcnow

NYSE_HOLIDAYS = {
    date(2025, 1, 1), date(2025, 1, 9), date(2025, 1, 20), date(2025, 2, 17), date(2025, 4, 18),
    date(2025, 5, 26), date(2025, 6, 19), date(2025, 7, 4), date(2025, 9, 1), date(2025, 11, 27),
    date(2025, 12, 25),
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
    date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 31),
    date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 12, 24),
}
NYSE_EARLY_CLOSE = {
    date(2025, 7, 3), date(2025, 11, 28), date(2025, 12, 24),
    date(2026, 11, 27), date(2026, 12, 24),
    date(2027, 11, 26),
}


@dataclass(frozen=True)
class Exchange:
    code: str
    city: str
    tz: str
    sessions: tuple[tuple[time, time], ...]
    holidays_modelled: bool = False

    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)

    def sessions_on(self, d: date) -> list[tuple[time, time]]:
        if d.weekday() >= 5:
            return []
        if self.code == "NY":
            if d in NYSE_HOLIDAYS:
                return []
            if d in NYSE_EARLY_CLOSE:
                return [(time(9, 30), time(13, 0))]
        return list(self.sessions)

    def is_open(self, now: datetime | None = None) -> bool:
        local = (now or utcnow()).astimezone(self.zone())
        t = local.time()
        return any(a <= t < b for a, b in self.sessions_on(local.date()))

    def last_close(self, now: datetime | None = None) -> datetime:
        """Most recent session close at or before `now` (UTC)."""
        local = (now or utcnow()).astimezone(self.zone())
        d = local.date()
        for _ in range(15):
            sess = self.sessions_on(d)
            if sess:
                close = datetime.combine(d, sess[-1][1], tzinfo=self.zone())
                if close <= local:
                    return close.astimezone(timezone.utc)
            d -= timedelta(days=1)
        return local.astimezone(timezone.utc)

    def status(self, now: datetime | None = None) -> dict:
        now = now or utcnow()
        local = now.astimezone(self.zone())
        return {
            "code": self.code,
            "city": self.city,
            "tz": self.tz,
            "local_time": local.strftime("%H:%M"),
            "open": self.is_open(now),
            "holidays_modelled": self.holidays_modelled,
        }


EXCHANGES = {
    "NY": Exchange("NY", "New York", "America/New_York", ((time(9, 30), time(16, 0)),), holidays_modelled=True),
    "LDN": Exchange("LDN", "London", "Europe/London", ((time(8, 0), time(16, 30)),)),
    "TKY": Exchange("TKY", "Tokyo", "Asia/Tokyo", ((time(9, 0), time(11, 30)), (time(12, 30), time(15, 30)))),
}

def _x(code, city, tz, *sessions):
    return Exchange(code, city, tz, tuple((time(*a), time(*b)) for a, b in sessions))


# Regular sessions of other markets (used only to label freshness; holidays not modelled)
OTHER_EXCHANGES = {
    "TOR": _x("TOR", "Toronto", "America/Toronto", ((9, 30), (16, 0))),
    "SAO": _x("SAO", "São Paulo", "America/Sao_Paulo", ((10, 0), (17, 0))),
    "MEX": _x("MEX", "Mexico City", "America/Mexico_City", ((8, 30), (15, 0))),
    "FRA": _x("FRA", "Frankfurt", "Europe/Berlin", ((9, 0), (17, 30))),
    "PAR": _x("PAR", "Paris", "Europe/Paris", ((9, 0), (17, 30))),
    "AMS": _x("AMS", "Amsterdam", "Europe/Amsterdam", ((9, 0), (17, 30))),
    "MAD": _x("MAD", "Madrid", "Europe/Madrid", ((9, 0), (17, 30))),
    "MIL": _x("MIL", "Milan", "Europe/Rome", ((9, 0), (17, 30))),
    "ZRH": _x("ZRH", "Zurich", "Europe/Zurich", ((9, 0), (17, 30))),
    "HKG": _x("HKG", "Hong Kong", "Asia/Hong_Kong", ((9, 30), (12, 0)), ((13, 0), (16, 0))),
    "SHA": _x("SHA", "Shanghai", "Asia/Shanghai", ((9, 30), (11, 30)), ((13, 0), (15, 0))),
    "SEO": _x("SEO", "Seoul", "Asia/Seoul", ((9, 0), (15, 30))),
    "SYD": _x("SYD", "Sydney", "Australia/Sydney", ((10, 0), (16, 0))),
    "BOM": _x("BOM", "Mumbai", "Asia/Kolkata", ((9, 15), (15, 30))),
    "TPE": _x("TPE", "Taipei", "Asia/Taipei", ((9, 0), (13, 30))),
    "SIN": _x("SIN", "Singapore", "Asia/Singapore", ((9, 0), (12, 0)), ((13, 0), (17, 0))),
}

# Yahoo-style suffix -> exchange used for freshness. Unknown suffixes fall back to NY.
_SUFFIX_EXCHANGE = {"L": "LDN", "T": "TKY", "TO": "TOR", "SA": "SAO", "MX": "MEX", "DE": "FRA", "F": "FRA", "PA": "PAR",
                    "AS": "AMS", "MC": "MAD", "MI": "MIL", "SW": "ZRH", "HK": "HKG", "SS": "SHA", "SZ": "SHA",
                    "KS": "SEO", "AX": "SYD", "NS": "BOM", "BO": "BOM", "TW": "TPE", "SI": "SIN"}
_INDEX_EXCHANGE = {"^FTSE": "LDN", "^N225": "TKY", "^GDAXI": "FRA", "^FCHI": "PAR", "^STOXX50E": "FRA",
                   "^GSPTSE": "TOR", "^BVSP": "SAO", "^MXX": "MEX", "^IBEX": "MAD", "^AEX": "AMS", "^SSMI": "ZRH",
                   "^HSI": "HKG", "^KS11": "SEO", "^AXJO": "SYD", "^BSESN": "BOM", "^TWII": "TPE", "^STI": "SIN"}


def _ex(code: str) -> Exchange:
    return EXCHANGES.get(code) or OTHER_EXCHANGES.get(code) or EXCHANGES["NY"]


def exchange_for(symbol: str) -> Exchange:
    s = symbol.upper()
    if s in _INDEX_EXCHANGE:
        return _ex(_INDEX_EXCHANGE[s])
    if "." in s:
        return _ex(_SUFFIX_EXCHANGE.get(s.rsplit(".", 1)[1], "NY"))
    return EXCHANGES["NY"]


REALTIME_MAX_AGE_S = 90


def classify(as_of: datetime | None, *, symbol: str = "", exchange: Exchange | None = None,
             always_open: bool = False, declared_delay_min: int | None = None,
             now: datetime | None = None) -> tuple[Freshness, int | None]:
    """Label a market-data point from its own timestamp, never from wishful thinking.

    - market closed (and data is from/after the last close)  -> END-OF-DAY
    - market open, data <= 90s old (and provider declares no delay) -> REAL-TIME
    - otherwise DELAYED by the observed age (or declared delay, whichever is larger)
    """
    now = now or utcnow()
    if as_of is None:
        return "END-OF-DAY", None
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    age_s = max(0.0, (now - as_of).total_seconds())
    ex = exchange or exchange_for(symbol)
    open_now = always_open or ex.is_open(now)
    if not open_now:
        if age_s < 4 * 86400:
            return "END-OF-DAY", None
        return "DELAYED", int(age_s // 60)
    delay = int(age_s // 60)
    if declared_delay_min:
        delay = max(delay, declared_delay_min)
    if age_s <= REALTIME_MAX_AGE_S and not declared_delay_min:
        return "REAL-TIME", None
    return "DELAYED", max(delay, 1)


def market_meta(source: str, as_of: datetime | None, symbol: str = "", **kw) -> Meta:
    fr, dm = classify(as_of, symbol=symbol, **kw)
    return Meta(source=source, fetched_at=iso(utcnow()), as_of=iso(as_of), freshness=fr, delay_min=dm)


def eod_meta(source: str, as_of: datetime | str | None = None, note: str | None = None) -> Meta:
    a = iso(as_of) if isinstance(as_of, datetime) else as_of
    return Meta(source=source, fetched_at=iso(utcnow()), as_of=a, freshness="END-OF-DAY", note=note)


def all_status(now: datetime | None = None) -> list[dict]:
    return [e.status(now) for e in EXCHANGES.values()]
