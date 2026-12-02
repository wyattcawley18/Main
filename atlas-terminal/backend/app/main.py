"""Atlas Terminal backend: FastAPI app serving the REST API, the live WebSocket and the built frontend."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import APP_NAME, ROOT, settings
from .core import db as dbmod
from .core import http
from .core.models import DataUnavailable
from .routers import company, equity, market, markets, ownership13, paper, phase_e, research, strat, tools, user
from .routers import settings as settings_router
from .services import userdata
from .services.live import hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Request URLs can contain API keys (e.g. FRED's api_key parameter): never log them.
for noisy in ("httpx", "httpcore", "websockets", "urllib3", "yfinance", "peewee"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("atlas")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await dbmod.init_db(settings.db_path)
    await userdata.ensure_default_watchlist()
    for fn in _startup_hooks:
        await fn()
    from .services.inst import migrate_cins
    await migrate_cins()
    from .services.ledger import migrate_positions
    await migrate_positions()
    from .services.tools import alert_engine
    await alert_engine.reload()
    alert_engine.broadcast = hub.broadcast_all
    if alert_engine not in hub.listeners:
        hub.listeners.append(alert_engine)
    from .services.paper import engine as paper_engine, ensure_default_account
    await ensure_default_account()
    await paper_engine.refresh_symbols()
    paper_engine.broadcast = hub.broadcast_all
    if paper_engine not in hub.listeners:
        hub.listeners.append(paper_engine)
    hub.start()
    from .services.insd import collector
    collector.alert_broadcast = hub.broadcast_all
    if not os.getenv("ATLAS_NO_WARM"):
        collector.start()
        alert_engine.start()
        from .services.brief import scheduler as brief_scheduler
        brief_scheduler.start()
    from .services.monitors import warm
    warm_task = asyncio.create_task(warm() if not os.getenv("ATLAS_NO_WARM") else asyncio.sleep(0))
    log.info("%s backend ready on http://localhost:%s", APP_NAME, settings.port)
    yield
    warm_task.cancel()
    await collector.stop()
    await alert_engine.stop()
    from .services.brief import scheduler as brief_scheduler
    await brief_scheduler.stop()
    await hub.stop()
    await http.close()
    if dbmod.db:
        await dbmod.db.close()


_startup_hooks: list = []

app = FastAPI(title=APP_NAME, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.exception_handler(DataUnavailable)
async def data_unavailable(request: Request, exc: DataUnavailable):
    content = {"error": {"what": exc.what, "reason": exc.reason, "attempts": exc.attempts}}
    if request.headers.get("x-atlas-client") == "1":
        # Our UI renders N/A + reasons itself; a 2xx keeps browser consoles free of failed-resource noise.
        return JSONResponse(status_code=200, content={**content, "status": exc.status})
    return JSONResponse(status_code=exc.status, content=content)


@app.exception_handler(ValueError)
async def bad_value(request: Request, exc: ValueError):
    content = {"error": {"reason": str(exc)}}
    if request.headers.get("x-atlas-client") == "1":
        return JSONResponse(status_code=200, content={**content, "status": 400})
    return JSONResponse(status_code=400, content=content)


for r in (market.router, company.router, equity.router, markets.router, tools.router, paper.router, ownership13.router, research.router, strat.router, phase_e.router, settings_router.router, user.router):
    app.include_router(r)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await hub.connect(ws)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                await hub.handle(ws, json.loads(raw))
            except (ValueError, TypeError):
                await ws.send_json({"type": "error", "reason": "bad message"})
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(ws)


# ---------------------------------------------------------------- frontend (built SPA)
DIST = ROOT / "frontend" / "dist"
if (DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/manifest.webmanifest", include_in_schema=False)
async def manifest():
    from .config import BRAND
    return JSONResponse(media_type="application/manifest+json", content={
        "name": APP_NAME, "short_name": BRAND.get("short_name", APP_NAME), "description": BRAND.get("tagline", ""),
        "start_url": "/", "display": "standalone", "background_color": "#000000", "theme_color": "#000000",
        "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"}, {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]})


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse(status_code=404, content={"error": {"reason": "unknown endpoint"}})
    f = DIST / path
    if path and f.is_file() and DIST in f.resolve().parents:
        return FileResponse(f)
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse(status_code=503, content={"error": {"reason": "frontend not built — run the start script"}})
