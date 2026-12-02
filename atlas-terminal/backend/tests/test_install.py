"""Install robustness: pinned requirements, the data-stack self-test, Yahoo error logging, Finnhub WS symbol filter."""
import logging
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.models import ProviderDown
from app.services.live import ws_eligible

ROOT = Path(__file__).resolve().parents[2]


def test_requirements_fully_pinned():
    lines = [l.split("#")[0].strip() for l in (ROOT / "backend" / "requirements.txt").read_text().splitlines()]
    reqs = [l for l in lines if l]
    names = {re.split(r"[=<>;\[ ]", l)[0].lower() for l in reqs}
    for must in ("pandas", "numpy", "python-dateutil", "pytz", "tzdata", "yfinance", "curl_cffi"):
        assert must in names, must
    for l in reqs:
        if not l.startswith("numpy") or ">=3.12" in l.replace(" ", "").replace('"', ""):
            assert "==" in l, f"not pinned: {l}"
    assert "python-dateutil==2.9" in "\n".join(reqs)          # 3.x/4.x not yet proven with pandas/yfinance


def test_doctor_offline_passes():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "doctor.py"), "--offline"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "pandas" in r.stdout and "All checks passed" in r.stdout and "KEY" not in r.stdout.upper().replace("KEYS", "")


def test_doctor_reports_failure_with_traceback(tmp_path):
    # a stand-in pandas that raises the laptop's error on use: the check must fail loudly with the traceback
    fake = tmp_path / "pandas"
    fake.mkdir()
    (fake / "__init__.py").write_text("class Timestamp:\n    @staticmethod\n    def now(tz):\n        raise SystemError('returned a result with an exception set')\n")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "doctor.py"), "--offline"], capture_output=True, text=True,
                       timeout=120, env={"PYTHONPATH": str(tmp_path), "PATH": ""})
    assert r.returncode == 1 and "FAIL  time zone convert" in r.stdout and "SystemError" in r.stdout and "delete the .venv" in r.stdout


async def test_yahoo_logs_traceback_once_per_error_type(caplog):
    from app.providers.yahoo import Yahoo
    y = Yahoo()

    def boom():
        raise SystemError("<class 'pandas._libs.lib.__pyx_defaults'> returned a result with an exception set")
    caplog.set_level(logging.WARNING, logger="atlas.yahoo")
    for _ in range(3):
        with pytest.raises(ProviderDown, match="SystemError"):
            await y._run(boom)
    recs = [r for r in caplog.records if r.name == "atlas.yahoo"]
    assert len(recs) == 1 and recs[0].exc_info and "boom" in recs[0].getMessage()


def test_ws_eligible():
    for ok in ("AAPL", "BRK.B", "SPY", "AEHR"):
        assert ws_eligible(ok), ok
    for bad in ("^GSPC", "FTSEMIB.MI", "VOD.L", "EURUSD=X", "CL=F", "BTC-USD"):
        assert not ws_eligible(bad), bad
