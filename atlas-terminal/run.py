#!/usr/bin/env python3
"""One-command launcher used by start.sh / start.bat (works on Windows, macOS, Linux).

1. checks Python 3.11+ and Node 20+
2. creates .venv and installs backend requirements (re-installs only when requirements change)
3. installs frontend packages and builds the UI (re-builds only when sources change)
4. starts the server and opens the browser
Flags: --setup (re-run the API key prompts), --no-setup, --no-browser, --port N, --rebuild,
       --dev (Vite hot reload on :5173 alongside the API),
       --install-autostart / --remove-autostart (Windows: start the server at login so alerts and the morning
       brief keep running; uses Windows' own Task Scheduler via PowerShell and your installed Python — no new .exe),
       --background (used by the login task: no browser, no prompts, no console window),
       --install-shortcut / --remove-shortcut (Windows: Desktop + Start-menu shortcut that opens the app in its own
       Microsoft Edge app window and starts the server if needed), --app (what the shortcut runs), --stop
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV = ROOT / ".venv"
IS_WIN = os.name == "nt"
BACKGROUND = False
BRAND = json.loads((ROOT / "atlas.config.json").read_text(encoding="utf-8"))
NAME = BRAND.get("app_name", "Atlas Terminal")


def say(msg: str) -> None:
    print(f"[{NAME}] {msg}", flush=True)


try:  # never crash on legacy Windows consoles that can't print some characters
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass


def die(msg: str) -> None:
    say(f"ERROR: {msg}")
    if IS_WIN and not BACKGROUND:
        input("Press Enter to close...")
    sys.exit(1)


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if IS_WIN else "bin/python")


def digest(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()


def newest_mtime(folder: Path) -> float:
    m = 0.0
    for p in folder.rglob("*"):
        if p.is_file():
            m = max(m, p.stat().st_mtime)
    return m


def find_portable_node() -> Path | None:
    """A Node.js 'Standalone Binary' zip extracted inside this folder (e.g. node-v26.14.0-win-x64\\ or node\\).
    Useful when Windows blocks the .msi installer (Smart App Control)."""
    exe = "node.exe" if IS_WIN else "node"
    candidates = [ROOT / "node"] + sorted(ROOT.glob("node-v*"), reverse=True)
    for d in candidates:
        for sub in (d, d / "bin"):
            if (sub / exe).is_file():
                return sub
        # zip extracted into a folder of the same name (node-v..\node-v..\node.exe)
        if d.is_dir():
            for inner in d.glob("node-v*"):
                if (inner / exe).is_file():
                    return inner
    return None


def check_versions() -> str:
    if sys.version_info < (3, 11):
        die(f"Python 3.11+ required, found {sys.version.split()[0]}. Install from https://www.python.org/downloads/")
    portable = find_portable_node()
    if portable:
        os.environ["PATH"] = str(portable) + os.pathsep + os.environ.get("PATH", "")
        say(f"Using portable Node.js from {portable.relative_to(ROOT)}")
    node = shutil.which("node")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not node or not npm:
        die("Node.js 20+ (with npm) is required. Install the LTS from https://nodejs.org/ - or, if Windows blocks "
            "the installer, download the 'Standalone Binary (.zip)' and extract it into this atlas-terminal folder.")
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major = int(out.lstrip("v").split(".")[0] or 0)
    if major < 20:
        die(f"Node 20+ required, found {out}. Install the LTS from https://nodejs.org/")
    say(f"Python {sys.version.split()[0]} / Node {out}")
    return npm


KEYS = [
    ("FINNHUB_API_KEY", "Finnhub API key (quotes, news, insiders)", "https://finnhub.io/register"),
    ("FMP_API_KEY", "Financial Modeling Prep API key (financials, estimates)", "https://site.financialmodelingprep.com/register"),
    ("FRED_API_KEY", "FRED API key (economic calendar & search)", "https://fredaccount.stlouisfed.org/apikeys"),
    ("COINGECKO_API_KEY", "CoinGecko Demo key (optional, crypto)", "https://www.coingecko.com/en/developers/dashboard"),
    ("OPENFIGI_API_KEY", "OpenFIGI API key (optional, faster 13F ticker mapping)", "https://www.openfigi.com/api"),
    ("SEC_USER_AGENT", 'SEC contact, your name and email, e.g. "Jane Doe jane@example.com" (required by the SEC)', ""),
    ("NTFY_TOPIC", "ntfy topic for phone alerts (optional) - install the free ntfy app and subscribe to a long random name, "
                   "e.g. atlas-k7f3q9m2x8", "https://ntfy.sh"),
    ("SMTP_HOST", "Email alerts (optional): your mail server, e.g. smtp.gmail.com", ""),
    ("SMTP_PORT", "Email alerts: SMTP port (587 for STARTTLS, 465 for SSL)", ""),
    ("SMTP_USER", "Email alerts: login (usually your email address)", ""),
    ("SMTP_PASSWORD", "Email alerts: password - use an APP password (Gmail: myaccount.google.com/apppasswords), not your normal one", ""),
    ("ALERT_EMAIL_TO", "Email alerts: where to send them", ""),
]
PLAIN_KEYS = {"SEC_USER_AGENT", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "ALERT_EMAIL_TO"}   # not secret: shown back in full
HIDDEN_KEYS = {"SMTP_PASSWORD"}                                                          # typed without echo


def read_env(path: Path) -> dict:
    vals = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def write_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == key and not line.lstrip().startswith("#"):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_env_file(force_setup: bool, no_setup: bool) -> None:
    env = ROOT / ".env"
    if not env.exists():
        shutil.copy(ROOT / ".env.example", env)
        say("Created .env (your private settings file; it is never uploaded).")
    vals = read_env(env)
    missing = [k for k in KEYS if not vals.get(k[0])]
    interactive = sys.stdin is not None and sys.stdin.isatty()
    if no_setup or not interactive or (not force_setup and (not missing or vals.get("ATLAS_SETUP_DONE") == "1")):
        if missing:
            say("Missing keys: " + ", ".join(k[0] for k in missing) + " - those functions show N/A. Run with --setup to add them.")
        return
    # --setup asks for every key (so wrong ones can be replaced); first run asks only for missing ones
    ask = KEYS if force_setup else missing
    say("Key setup: paste each key and press Enter. Press Enter alone to keep the current value / skip.")
    for key, label, url in ask:
        print("")
        print(f"  {label}")
        if url:
            print(f"  Get one free at: {url}")
        if vals.get(key):
            shown = vals[key] if key in PLAIN_KEYS else ("set" if key in HIDDEN_KEYS else f"set, ends in ...{vals[key][-3:]}")
            print(f"  (currently {shown})")
        try:
            if key in HIDDEN_KEYS:
                import getpass
                v = getpass.getpass(f"  {key} (typing is hidden) = ").strip()
            else:
                v = input(f"  {key} = ").strip().strip('"').strip("'")
        except EOFError:
            break
        if v:
            if key == "SEC_USER_AGENT" and "@" not in v:
                print("  (needs an email address - skipped; SEC filings will show N/A)")
                continue
            write_env_value(env, key, v)
    write_env_value(env, "ATLAS_SETUP_DONE", "1")
    say("Saved to .env. You can edit that file any time, or run again with --setup.")


def ensure_backend() -> None:
    py = venv_python()
    if not py.exists():
        say("Creating Python virtual environment (.venv)...")
        venv.EnvBuilder(with_pip=True).create(VENV)
    req = BACKEND / "requirements.txt"
    stamp = VENV / ".requirements.sha256"
    want = digest(req)
    if not stamp.exists() or stamp.read_text() != want:
        say("Installing backend packages (first run takes a minute)...")
        r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(req)])
        if r.returncode:
            die("pip install failed (see output above)")
        stamp.write_text(want)
    # Quick offline self-test of the data stack (pandas / time zones) so a broken install is reported here,
    # not as "N/A — SystemError" in every Yahoo-backed panel.
    r = subprocess.run([str(py), str(ROOT / "tools" / "doctor.py"), "--offline", "--quiet"], capture_output=True, text=True)
    if r.returncode:
        say("WARNING: the Python data libraries failed a self-test - Yahoo-based data (indices, bid/ask, history) "
            "will show N/A.\n" + (r.stdout + r.stderr).strip()[-1500:] + "\n"
            "  Fix: close Atlas, delete the .venv folder in this folder, and start again. "
            "Details: python run.py --doctor")


def run_doctor() -> int:
    """`python run.py --doctor`: versions + offline and live Yahoo checks, with full errors (no keys printed)."""
    check_versions()
    ensure_backend()
    return subprocess.run([str(venv_python()), str(ROOT / "tools" / "doctor.py")]).returncode


def ensure_frontend(npm: str, force: bool) -> None:
    lock = FRONTEND / "package-lock.json"
    stamp = FRONTEND / "node_modules" / ".atlas-lock.sha256"
    want = digest(FRONTEND / "package.json", lock)
    if not stamp.exists() or stamp.read_text() != want:
        say("Installing frontend packages...")
        cmd = [npm, "ci" if lock.exists() else "install", "--no-audit", "--no-fund"]
        if subprocess.run(cmd, cwd=FRONTEND, shell=IS_WIN).returncode:
            die("npm install failed (see output above)")
        stamp.write_text(want)
    index = FRONTEND / "dist" / "index.html"
    src_m = max(newest_mtime(FRONTEND / "src"), newest_mtime(FRONTEND / "public"), (FRONTEND / "index.html").stat().st_mtime)
    if force or not index.exists() or index.stat().st_mtime < src_m:
        say("Building the UI...")
        if subprocess.run([npm, "run", "build"], cwd=FRONTEND, shell=IS_WIN).returncode:
            die("frontend build failed (see output above)")


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


TASK_NAME = f"{NAME} (start at login)"


def autostart_script() -> str:
    """PowerShell that registers a per-user logon task running `pythonw run.py --background` (signed Python, no console)."""
    pyw = VENV / "Scripts" / "pythonw.exe"

    def q(x) -> str:
        return "'" + str(x).replace("'", "''") + "'"
    arg = '"' + str(ROOT / "run.py") + '" --background'
    desc = "Starts " + NAME + " at login (alerts, morning brief). Remove with: python run.py --remove-autostart"
    return (f"$a = New-ScheduledTaskAction -Execute {q(pyw)} -Argument {q(arg)} -WorkingDirectory {q(ROOT)}; "
            f"$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
            f"$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero); "
            f"Register-ScheduledTask -TaskName {q(TASK_NAME)} -Action $a -Trigger $t -Settings $s "
            f"-Description {q(desc)} -Force | Out-Null")


def install_autostart() -> None:
    if not IS_WIN:
        die("--install-autostart is for Windows. On macOS/Linux add `python3 run.py --background` to your login items instead.")
    if not (VENV / "Scripts" / "pythonw.exe").exists():
        die("Run the normal start once first (it creates the .venv this task uses).")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", autostart_script()], capture_output=True, text=True)
    if r.returncode != 0:
        die("could not create the login task: " + (r.stderr or r.stdout).strip()[:400])
    say(f'Done: "{TASK_NAME}" will start {NAME} in the background each time you log in to Windows.')
    say("Open it any time at http://localhost:" + str(BRAND.get("port", 8765)) + "/  -  remove with: python run.py --remove-autostart")


def remove_autostart() -> None:
    if not IS_WIN:
        die("--remove-autostart is for Windows.")
    name = TASK_NAME.replace("'", "''")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", f"Unregister-ScheduledTask -TaskName '{name}' -Confirm:$false"],
                       capture_output=True, text=True)
    say("Login task removed." if r.returncode == 0 else "No login task found (nothing to remove).")


PID_FILE = ROOT / "data" / "server.pid"


def app_port() -> int:
    return int(os.environ.get("ATLAS_PORT", BRAND.get("port", 8765)))


def server_up(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def edge_exe() -> str | None:
    """Microsoft Edge (signed, built into Windows) — used in app mode: its own window, no tabs or address bar."""
    cands = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            cands.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for c in cands:
        if c.exists():
            return str(c)
    return shutil.which("msedge") or shutil.which("microsoft-edge")


def notify(msg: str) -> None:
    """Message box when running without a console (pythonw), else print."""
    if IS_WIN and (sys.stdout is None or BACKGROUND or os.path.basename(sys.executable).lower() == "pythonw.exe"):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, NAME, 0x40)
            return
        except Exception:
            pass
    say(msg)


def app_mode() -> None:
    port = app_port()
    url = f"http://localhost:{port}/"
    if not server_up(port):
        py = VENV / ("Scripts/pythonw.exe" if IS_WIN else "bin/python")
        if not py.exists():
            return notify(f"Run start.bat once first (it installs everything {NAME} needs), then use this shortcut again.")
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if IS_WIN else 0
        subprocess.Popen([str(py), str(ROOT / "run.py"), "--background"], cwd=ROOT, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(720):              # first start may build the UI (a few minutes on slow machines)
            if server_up(port):
                break
            time.sleep(0.25)
        else:
            return notify(f"{NAME} did not start within 3 minutes. Details: {ROOT / 'data' / 'autostart.log'}")
    exe = edge_exe()
    if exe:
        subprocess.Popen([exe, f"--app={url}", "--window-size=1600,950", "--start-maximized"])
    else:
        webbrowser.open(url)


def shortcut_script(remove: bool = False) -> str:
    def q(x) -> str:
        return "'" + str(x).replace("'", "''") + "'"
    name = NAME + ".lnk"
    head = "$dirs = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')); "
    if remove:
        return head + f"foreach ($d in $dirs) {{ $p = Join-Path $d {q(name)}; if (Test-Path -LiteralPath $p) {{ Remove-Item -LiteralPath $p }} }}"
    pyw = VENV / "Scripts" / "pythonw.exe"
    ico = FRONTEND / "public" / "atlas.ico"
    return (head + "$ws = New-Object -ComObject WScript.Shell; "
            f"foreach ($d in $dirs) {{ $s = $ws.CreateShortcut((Join-Path $d {q(name)})); $s.TargetPath = {q(pyw)}; "
            f"$s.Arguments = {q(chr(34) + str(ROOT / 'run.py') + chr(34) + ' --app')}; $s.WorkingDirectory = {q(ROOT)}; "
            f"$s.IconLocation = {q(str(ico) + ',0')}; $s.Description = {q(BRAND.get('tagline', NAME))}; $s.Save() }}")


def install_shortcut() -> None:
    if not IS_WIN:
        die("--install-shortcut is for Windows. Elsewhere, bookmark http://localhost:" + str(app_port()) + "/ or run: python3 run.py --app")
    if not (VENV / "Scripts" / "pythonw.exe").exists():
        die("Run start.bat once first (it creates the .venv the shortcut uses).")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", shortcut_script()], capture_output=True, text=True)
    if r.returncode != 0:
        die("could not create the shortcuts: " + (r.stderr or r.stdout).strip()[:400])
    say(f'Done: "{NAME}" is on your Desktop and in the Start menu. It opens in its own Edge window and starts the server if needed.')
    say("Stop the background server with: python run.py --stop   ·   remove the shortcuts with: python run.py --remove-shortcut")


def remove_shortcut() -> None:
    if not IS_WIN:
        die("--remove-shortcut is for Windows.")
    subprocess.run(["powershell", "-NoProfile", "-Command", shortcut_script(remove=True)], capture_output=True, text=True)
    say("Shortcuts removed.")


def stop_server() -> None:
    import signal
    port = app_port()
    try:
        pid = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        pid = None
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        PID_FILE.unlink(missing_ok=True)
    for _ in range(40):
        if not server_up(port):
            return say(f"{NAME} stopped.")
        time.sleep(0.25)
    say(f"{NAME} is still running on port {port} — if you started it with start.bat, close that window (or press Ctrl+C in it).")


def main() -> None:
    args = sys.argv[1:]
    if "--app" in args:
        return app_mode()
    if "--install-shortcut" in args:
        return install_shortcut()
    if "--remove-shortcut" in args:
        return remove_shortcut()
    if "--stop" in args:
        return stop_server()
    if "--doctor" in args:
        sys.exit(run_doctor())
    if "--install-autostart" in args:
        return install_autostart()
    if "--remove-autostart" in args:
        return remove_autostart()
    if "--background" in args:
        global BACKGROUND
        BACKGROUND = True
        args += ["--no-browser", "--no-setup"]
        log = ROOT / "data" / "autostart.log"
        log.parent.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)
    port = int(os.environ.get("ATLAS_PORT", BRAND.get("port", 8765)))
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    npm = check_versions()
    ensure_env_file("--setup" in args, "--no-setup" in args)
    ensure_backend()
    if "--dev" not in args:
        ensure_frontend(npm, "--rebuild" in args)
    if not port_free(port):
        if BACKGROUND:
            say(f"{NAME} is already running on port {port} - nothing to do.")
            return
        die(f"Port {port} is already in use - is {NAME} already running? Use --port to pick another.")

    env = {**os.environ, "ATLAS_PORT": str(port), "PYTHONUNBUFFERED": "1"}
    say(f"Starting server on http://localhost:{port}  (Ctrl+C to stop)")
    out = {"stdout": sys.stdout, "stderr": subprocess.STDOUT} if BACKGROUND else {}   # background: server errors go to the log too
    server = subprocess.Popen([str(venv_python()), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                               "--port", str(port), "--log-level", "warning"], cwd=BACKEND, env=env, **out)
    procs = [server]
    if BACKGROUND:
        PID_FILE.parent.mkdir(exist_ok=True)
        PID_FILE.write_text(str(server.pid))
    if "--dev" in args:
        procs.append(subprocess.Popen([npm, "run", "dev"], cwd=FRONTEND, env=env, shell=IS_WIN))
    url = f"http://localhost:{5173 if '--dev' in args else port}/"
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=1)
            break
        except Exception:
            if server.poll() is not None:
                die("server exited during startup (see output above)")
            time.sleep(0.25)
    say(f"Ready: {url}  (this window must stay open; press Ctrl+C to stop)")
    if "--no-browser" not in args:
        webbrowser.open(url)
    try:
        server.wait()
    except KeyboardInterrupt:
        say("Stopping...")
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        if BACKGROUND:
            PID_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
