from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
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
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.get("/api/health")
async def health():
    engine = get_engine()
    store = get_store()
    return {
        "ok": True,
        "service": "pulse-quant",
        "demo_mode": getattr(engine.provider, "status", "demo") == "demo",
        "data_status": getattr(engine.provider, "status", "demo"),
        "data_reason": getattr(engine.provider, "status_reason", "Demo simulation data"),
        "upstox_configured": settings.upstox_configured,
        "persistence": store.backend,
        "telegram": settings.telegram_configured,
        "scans": engine.scan_count,
    }


@app.get("/api/dashboard")
async def dashboard():
    return await get_engine().ensure_fresh()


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


@app.get("/api/plan")
async def trading_plan():
    snapshot = await get_engine().ensure_fresh()
    return snapshot.trading_plan


@app.post("/api/plan/generate")
async def generate_plan():
    snapshot = await get_engine().scan_once()
    return {"ok": True, "plan_date": snapshot.trading_plan.plan_date if snapshot.trading_plan else None, "plan": snapshot.trading_plan}


@app.post("/api/plan/alert")
async def alert_plan():
    engine = get_engine()
    if engine.latest is None or engine.latest.trading_plan is None:
        await engine.scan_once()
    plan = engine.latest.trading_plan
    sent = await engine.alerter.dispatch_trading_plan(plan)
    note = await engine.notifications.notify_plan(plan)
    return {
        "ok": True,
        "sent": sent,
        "in_app": note is not None,
        "telegram_enabled": engine.alerter.enabled,
        "preview": engine.alerter.format_trading_plan(plan),
    }


@app.get("/api/notifications")
async def list_notifications(unread: bool = Query(default=False), category: Optional[str] = Query(default=None)):
    center = get_engine().notifications
    rows = center.list(unread_only=unread, category=category)
    return {"notifications": rows, "unread_count": center.unread_count()}


@app.post("/api/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str):
    note = await get_engine().notifications.mark_read(notification_id)
    if note is None:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "notification": note, "unread_count": get_engine().notifications.unread_count()}


@app.post("/api/notifications/read-all")
async def mark_all_notifications_read():
    count = await get_engine().notifications.mark_all_read()
    return {"ok": True, "marked": count, "unread_count": 0}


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


if FRONTEND_DIST.exists():
    app.frontend("/", directory=str(FRONTEND_DIST), fallback="index.html")
