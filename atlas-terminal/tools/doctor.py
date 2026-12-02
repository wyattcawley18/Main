"""Checks the Python data stack Atlas uses for Yahoo data (pandas / numpy / dateutil / yfinance).

Run through `python run.py --doctor` (uses Atlas's own .venv). `--offline` skips the live Yahoo calls;
run.py does that quietly on every start so a broken install is reported at startup, not as N/A panels.
Prints versions and, on failure, the full error so it can be shared. Prints no keys or personal data.
"""
from __future__ import annotations

import platform
import sys
import traceback

OFFLINE = "--offline" in sys.argv
QUIET = "--quiet" in sys.argv
failures: list[str] = []


def out(msg: str) -> None:
    if not QUIET:
        print(msg, flush=True)


def check(name: str, fn) -> None:
    try:
        res = fn()
        out(f"  OK    {name}" + (f"  ({res})" if res else ""))
    except Exception:
        failures.append(name)
        print(f"  FAIL  {name}", flush=True)
        print("        " + traceback.format_exc().rstrip().replace("\n", "\n        "), flush=True)


def versions() -> None:
    from importlib import metadata
    out(f"Python {sys.version.split()[0]} ({platform.architecture()[0]}, {platform.machine()}) on {platform.platform()}")
    for pkg in ("pandas", "numpy", "python-dateutil", "pytz", "tzdata", "yfinance", "curl_cffi"):
        try:
            v = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            v = "not installed"
        out(f"  {pkg:16} {v}")


def offline_checks() -> None:
    def imports():
        import pandas  # noqa: F401
        import yfinance  # noqa: F401

    def tz_now():
        import pandas as pd
        return str(pd.Timestamp.now("UTC").tz_convert("America/New_York").tzinfo)

    def tz_index():
        import pandas as pd
        idx = pd.to_datetime([1700000000, 1700086400], unit="s", utc=True).tz_convert("America/New_York")
        loc = pd.DatetimeIndex(["2024-01-02", "1950-01-03"]).tz_localize("America/New_York")
        return f"{idx[0].isoformat()} / {loc[1].isoformat()}"

    def pytz_frame():
        import pandas as pd
        import pytz
        df = pd.DataFrame({"Close": [1.0, 2.0]}, index=pd.DatetimeIndex(["2024-01-02", "2024-01-03"]))
        df.index = df.index.tz_localize(pytz.timezone("America/New_York"))
        return f"{len(df[df['Close'] > 1])} row"

    def dateutil_parse():
        import pandas as pd
        return pd.to_datetime("Jan 5, 2024 4:00PM").isoformat()

    check("import pandas + yfinance", imports)
    check("time zone convert (zoneinfo)", tz_now)
    check("time zone index (incl. pre-1970)", tz_index)
    check("pytz-localised DataFrame filter", pytz_frame)
    check("date parsing (dateutil)", dateutil_parse)


def live_checks() -> None:
    import yfinance as yf
    try:
        yf.config.debug.hide_exceptions = False          # surface the real error instead of an empty frame
    except AttributeError:
        pass

    def hist(sym):
        def f():
            df = yf.Ticker(sym).history(period="5d")
            return f"{len(df)} rows, last {df.index[-1].date()}" if len(df) else "0 rows"
        return f

    def fast_info():
        fi = yf.Ticker("AAPL").fast_info
        return f"last {fi['lastPrice']:.2f}"

    check("Yahoo history AAPL", hist("AAPL"))
    check("Yahoo history ^GSPC", hist("^GSPC"))
    check("Yahoo quote AAPL", fast_info)


def main() -> int:
    if not QUIET:
        print("Atlas data-stack check", flush=True)
    versions()
    out("Offline checks:")
    offline_checks()
    if not OFFLINE and not failures:
        out("Live Yahoo checks (needs internet):")
        live_checks()
    if failures:
        print(f"\n{len(failures)} check(s) failed: {', '.join(failures)}", flush=True)
        if not QUIET:
            print("Fix to try first: close Atlas, delete the .venv folder inside atlas-terminal, start again "
                  "(packages reinstall at the tested versions).", flush=True)
        return 1
    out("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
