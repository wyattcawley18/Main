"""Phase F — SET settings API (validation, aliases), brand logo + manifest, run.py app mode / shortcuts / stop,
and the generated icons. Windows-only actions are tested through the commands they would run."""
import importlib.util
import json
import struct
from pathlib import Path, PureWindowsPath

import pytest

from app.routers import settings as S

ROOT = Path(__file__).resolve().parents[2]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ================================================================== settings
def test_validate_defaults_and_ranges():
    assert S.validate({}) == S.DEFAULTS
    ok = S.validate({"theme": "light", "fontSize": "14", "density": "compact", "decimals": 4, "timeZone": "America/New_York", "numberFormat": "de-DE"})
    assert ok["fontSize"] == 14 and ok["theme"] == "light" and ok["timeZone"] == "America/New_York"
    for bad in ({"theme": "pink"}, {"fontSize": 30}, {"decimals": 9}, {"density": "huge"}, {"numberFormat": "xx"}, {"timeZone": "Mars/Base"}, {"fontSize": "big"}):
        with pytest.raises(ValueError):
            S.validate(bad)


def test_validate_aliases():
    s = S.validate({"aliases": [{"name": "mytech", "kind": "layout", "value": "Tech"}, {"name": "AM", "kind": "command", "value": "SPY CH 1D; NEWS"}]})
    assert [a["name"] for a in s["aliases"]] == ["MYTECH", "AM"]
    for bad in ([{"name": "X", "kind": "layout", "value": "T"}], [{"name": "9AB", "kind": "layout", "value": "T"}],
                [{"name": "AB", "kind": "macro", "value": "T"}], [{"name": "AB", "kind": "layout", "value": ""}],
                [{"name": "AB", "kind": "layout", "value": "T"}, {"name": "ab", "kind": "command", "value": "X"}]):
        with pytest.raises(ValueError):
            S.validate({"aliases": bad})


async def test_settings_round_trip():
    assert (await S.get_settings())["settings"] == S.DEFAULTS
    await S.put_settings({"theme": "green", "aliases": [{"name": "AM", "kind": "command", "value": "SPY CH"}]})
    got = (await S.get_settings())["settings"]
    assert got["theme"] == "green" and got["aliases"][0]["name"] == "AM"
    with pytest.raises(ValueError):
        await S.put_settings({"theme": "nope"})
    assert (await S.get_settings())["settings"]["theme"] == "green"      # a rejected save changes nothing


async def test_brand_logo(monkeypatch, tmp_path):
    monkeypatch.setattr(S, "ROOT", tmp_path)
    monkeypatch.setattr(S, "BRAND", {})
    r = await S.brand_logo()
    assert r.status_code == 404
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(S, "BRAND", {"logo": "logo.png"})
    r = await S.brand_logo()
    assert r.status_code == 200 and r.media_type == "image/png"
    outside = tmp_path.parent / "secret.png"
    outside.write_bytes(b"x")
    monkeypatch.setattr(S, "BRAND", {"logo": "../secret.png"})
    assert (await S.brand_logo()).status_code == 404                    # no reading outside the app folder
    (tmp_path / "notes.txt").write_text("x")
    monkeypatch.setattr(S, "BRAND", {"logo": "notes.txt"})
    assert (await S.brand_logo()).status_code == 404


async def test_manifest():
    from app.main import manifest
    r = await manifest()
    body = json.loads(r.body)
    assert body["display"] == "standalone" and {i["sizes"] for i in body["icons"]} == {"192x192", "512x512"} and body["name"]


# ================================================================== run.py
@pytest.fixture
def run(monkeypatch):
    m = load("atlas_run_f", "run.py")
    calls = {"popen": [], "browser": [], "notify": []}

    class P:
        def __init__(self, args, **kw):
            calls["popen"].append(args)
    monkeypatch.setattr(m.subprocess, "Popen", P)
    monkeypatch.setattr(m.webbrowser, "open", lambda u: calls["browser"].append(u))
    monkeypatch.setattr(m, "notify", lambda msg: calls["notify"].append(msg))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    return m, calls


def test_app_mode_reuses_running_server_and_opens_edge(run, monkeypatch):
    m, calls = run
    monkeypatch.setattr(m, "server_up", lambda port: True)
    monkeypatch.setattr(m, "edge_exe", lambda: r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    m.app_mode()
    assert len(calls["popen"]) == 1 and calls["popen"][0][0].endswith("msedge.exe") and calls["popen"][0][1].startswith("--app=http://localhost:")


def test_app_mode_starts_server_then_falls_back_to_browser(run, monkeypatch, tmp_path):
    m, calls = run
    ups = iter([False, False, True])
    monkeypatch.setattr(m, "server_up", lambda port: next(ups))
    monkeypatch.setattr(m, "edge_exe", lambda: None)
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("")
    (venv / "Scripts").mkdir()
    (venv / "Scripts" / "pythonw.exe").write_text("")
    monkeypatch.setattr(m, "VENV", venv)
    m.app_mode()
    assert calls["popen"][0][-1] == "--background" and calls["browser"] == [f"http://localhost:{m.app_port()}/"]


def test_app_mode_without_install_explains(run, monkeypatch, tmp_path):
    m, calls = run
    monkeypatch.setattr(m, "server_up", lambda port: False)
    monkeypatch.setattr(m, "VENV", tmp_path / "missing")
    m.app_mode()
    assert calls["popen"] == [] and "start.bat" in calls["notify"][0]


def test_shortcut_scripts_quote_paths(run):
    m, _ = run
    m.ROOT = PureWindowsPath(r"C:\Users\Jo O'Neil\Downloads\atlas")
    m.VENV, m.FRONTEND = m.ROOT / ".venv", m.ROOT / "frontend"
    s = m.shortcut_script()
    assert r"'C:\Users\Jo O''Neil\Downloads\atlas\.venv\Scripts\pythonw.exe'" in s
    assert "--app'" in s and r"atlas.ico,0'" in s and "GetFolderPath('Desktop')" in s and "GetFolderPath('Programs')" in s
    r = m.shortcut_script(remove=True)
    assert "Remove-Item -LiteralPath" in r and "pythonw" not in r


def test_stop_uses_pid_file(run, monkeypatch, tmp_path):
    m, _ = run
    killed = []
    monkeypatch.setattr(m.os, "kill", lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(m, "PID_FILE", tmp_path / "server.pid")
    (tmp_path / "server.pid").write_text("4242")
    monkeypatch.setattr(m, "server_up", lambda port: False)
    m.stop_server()
    assert killed == [4242] and not (tmp_path / "server.pid").exists()


# ================================================================== icons
def test_generated_icons_are_valid():
    pub = ROOT / "frontend" / "public"
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512)):
        b = (pub / name).read_bytes()
        assert b[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", b[16:24]) == (size, size)
    ico = (pub / "atlas.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", ico[:6])
    assert (reserved, kind, count) == (0, 1, 4)
    m = load("make_icons", "tools/make_icons.py")
    assert m.render(16)[:8] == b"\x89PNG\r\n\x1a\n"


async def test_app_starts_up_and_shuts_down(tmp_path, monkeypatch):
    """Runs the real FastAPI lifespan (startup + shutdown) — catches import/name clashes the unit tests can't."""
    from app import main as M
    monkeypatch.setattr(M.settings, "db_path", tmp_path / "startup.sqlite3")
    assert hasattr(M.settings, "port")                      # the config object, not a router module
    async with M.lifespan(M.app):
        pass
