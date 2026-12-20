from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.engine.scanner import get_engine
from app.persistence.store import get_store

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("pulse-quant")


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = get_engine()
    try:
        await engine.scan_once()
    except Exception:
        logger.exception("Initial scan failed")
    task = asyncio.create_task(engine.run_forever())
    app.state.scan_task = task
    yield
    engine.stop()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await engine.provider.close()


app = FastAPI(title="Pulse Quant", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    engine = get_engine()
    store = get_store()
    return {
        "ok": True,
        "service": "pulse-quant",
        "demo_mode": settings.demo_mode or not settings.upstox_configured,
        "data_status": getattr(engine.provider, "status", "demo"),
        "persistence": store.backend,
        "telegram": settings.telegram_configured,
        "scans": engine.scan_count,
        "last_error": engine.last_error,
    }


@app.get("/api/dashboard")
async def dashboard():
    engine = get_engine()
    if engine.latest is None:
        await engine.scan_once()
    return engine.latest


@app.get("/api/signals")
async def signals(category: Optional[str] = Query(default=None)):
    engine = get_engine()
    rows = engine.latest.signals if engine.latest else []
    if category:
        rows = [s for s in rows if s.category.value == category]
    return {"signals": rows}


@app.get("/api/options/{underlying}")
async def options(underlying: str):
    engine = get_engine()
    if engine.latest is None:
        await engine.scan_once()
    key = underlying.upper()
    if key == "SENSEX":
        return engine.latest.sensex_options
    return engine.latest.nifty_options


@app.get("/api/news")
async def news():
    engine = get_engine()
    if engine.latest is None:
        await engine.scan_once()
    return {"events": engine.latest.events}


@app.post("/api/scan")
async def trigger_scan():
    snapshot = await get_engine().scan_once()
    return {"ok": True, "signals": len(snapshot.signals), "generated_at": snapshot.generated_at}


@app.post("/api/journal")
async def journal(signal_id: str, outcome: str, pnl: float = 0.0, notes: str = ""):
    row = await get_store().journal_outcome(signal_id, outcome, pnl, notes)
    return row


@app.websocket("/ws/live")
async def live_feed(ws: WebSocket):
    await ws.accept()
    engine = get_engine()
    try:
        while True:
            if engine.latest is not None:
                await ws.send_json(engine.latest.model_dump(mode="json"))
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("websocket closed")
        try:
            await ws.close()
        except Exception:
            pass
