#!/usr/bin/env python3
"""One-command launcher used by start.sh / start.bat (works on Windows, macOS, Linux).

1. checks Python 3.11+ and Node 20+
2. creates .venv and installs backend requirements (re-installs only when requirements change)
3. installs frontend packages and builds the UI (re-builds only when sources change)
4. starts the server and opens the browser
Flags: --no-browser, --port N, --rebuild, --dev (Vite hot reload on :5173 alongside the API)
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
BRAND = json.loads((ROOT / "atlas.config.json").read_text(encoding="utf-8"))
NAME = BRAND.get("app_name", "Atlas Terminal")


def say(msg: str) -> None:
    print(f"[{NAME}] {msg}", flush=True)


def die(msg: str) -> None:
    say(f"ERROR: {msg}")
    if IS_WIN:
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


def check_versions() -> str:
    if sys.version_info < (3, 11):
        die(f"Python 3.11+ required, found {sys.version.split()[0]}. Install from https://www.python.org/downloads/")
    node = shutil.which("node")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not node or not npm:
        die("Node.js 20+ (with npm) is required. Install the LTS from https://nodejs.org/")
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major = int(out.lstrip("v").split(".")[0] or 0)
    if major < 20:
        die(f"Node 20+ required, found {out}. Install the LTS from https://nodejs.org/")
    say(f"Python {sys.version.split()[0]} · Node {out}")
    return npm


def ensure_env_file() -> None:
    env = ROOT / ".env"
    if not env.exists():
        shutil.copy(ROOT / ".env.example", env)
        say("Created .env from .env.example — add your API keys there (see README). Starting anyway;")
        say("functions whose provider has no key will show N/A with the reason.")


def ensure_backend() -> None:
    py = venv_python()
    if not py.exists():
        say("Creating Python virtual environment (.venv)…")
        venv.EnvBuilder(with_pip=True).create(VENV)
    req = BACKEND / "requirements.txt"
    stamp = VENV / ".requirements.sha256"
    want = digest(req)
    if not stamp.exists() or stamp.read_text() != want:
        say("Installing backend packages (first run takes a minute)…")
        r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(req)])
        if r.returncode:
            die("pip install failed (see output above)")
        stamp.write_text(want)


def ensure_frontend(npm: str, force: bool) -> None:
    lock = FRONTEND / "package-lock.json"
    stamp = FRONTEND / "node_modules" / ".atlas-lock.sha256"
    want = digest(FRONTEND / "package.json", lock)
    if not stamp.exists() or stamp.read_text() != want:
        say("Installing frontend packages…")
        cmd = [npm, "ci" if lock.exists() else "install", "--no-audit", "--no-fund"]
        if subprocess.run(cmd, cwd=FRONTEND, shell=IS_WIN).returncode:
            die("npm install failed (see output above)")
        stamp.write_text(want)
    index = FRONTEND / "dist" / "index.html"
    src_m = max(newest_mtime(FRONTEND / "src"), (FRONTEND / "index.html").stat().st_mtime)
    if force or not index.exists() or index.stat().st_mtime < src_m:
        say("Building the UI…")
        if subprocess.run([npm, "run", "build"], cwd=FRONTEND, shell=IS_WIN).returncode:
            die("frontend build failed (see output above)")


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def main() -> None:
    args = sys.argv[1:]
    port = int(os.environ.get("ATLAS_PORT", BRAND.get("port", 8765)))
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    npm = check_versions()
    ensure_env_file()
    ensure_backend()
    if "--dev" not in args:
        ensure_frontend(npm, "--rebuild" in args)
    if not port_free(port):
        die(f"Port {port} is already in use — is {NAME} already running? Use --port to pick another.")

    env = {**os.environ, "ATLAS_PORT": str(port), "PYTHONUNBUFFERED": "1"}
    say(f"Starting server on http://localhost:{port}  (Ctrl+C to stop)")
    server = subprocess.Popen([str(venv_python()), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                               "--port", str(port), "--log-level", "warning"], cwd=BACKEND, env=env)
    procs = [server]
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
    say(f"Ready → {url}")
    if "--no-browser" not in args:
        webbrowser.open(url)
    try:
        server.wait()
    except KeyboardInterrupt:
        say("Stopping…")
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()


if __name__ == "__main__":
    main()
