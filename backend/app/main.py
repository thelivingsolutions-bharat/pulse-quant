from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings
from app.engine.scanner import get_engine
from app.identity import require_viewer, require_viewer_ws
from app.persistence.store import get_store
from app.ratelimit import limit_expensive

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("pulse-quant")


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = get_engine()
    # Bind immediately. Live Upstox scans run in the background and must not block startup.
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


def _docs_enabled() -> bool:
    if os.environ.get("CURSOR_APP_ID") or os.environ.get("NODE_ENV", "").lower() == "production":
        return False
    return settings.app_env.lower() not in {"production", "prod"}


_docs = _docs_enabled()
app = FastAPI(
    title="Pulse Quant",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)
app.add_middleware(GZipMiddleware, minimum_size=500)


class HashedAssetCacheMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


app.add_middleware(HashedAssetCacheMiddleware)
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.get("/api/health")
async def health():
    engine = get_engine()
    store = get_store()
    snapshot = await engine.serve_cached()
    status = snapshot.data_status.value if hasattr(snapshot.data_status, "value") else str(snapshot.data_status)
    return {
        "ok": True,
        "service": "pulse-quant",
        "demo_mode": status == "demo",
        "data_status": status,
        "data_reason": snapshot.data_reason,
        "upstox_configured": engine.settings.upstox_configured,
        "last_attempt_ist": engine.last_attempt_ist(),
        "hydrate_stage": engine.hydrate_stage,
        "last_timeout": engine.last_timeout,
        "persistence": store.backend,
        "telegram": settings.telegram_configured,
        "scans": engine.scan_count,
    }


@app.get("/api/dashboard")
@app.get("/api/snapshot")
async def dashboard():
    return await get_engine().serve_cached()


@app.get("/api/signals")
async def signals(category: Optional[str] = Query(default=None)):
    engine = get_engine()
    rows = engine.latest.signals if engine.latest else []
    if category:
        rows = [s for s in rows if s.category.value == category]
    return {"signals": rows}


@app.get("/api/options/{underlying}")
async def options(underlying: str):
    snapshot = await get_engine().serve_cached()
    key = underlying.upper()
    if key == "SENSEX":
        return snapshot.sensex_options
    return snapshot.nifty_options


@app.get("/api/news")
async def news():
    snapshot = await get_engine().serve_cached()
    return {"events": snapshot.events}


@app.get("/api/plan")
async def trading_plan():
    snapshot = await get_engine().serve_cached()
    return snapshot.trading_plan


@app.post("/api/plan/generate")
async def generate_plan(_: None = Depends(require_viewer), __: None = Depends(limit_expensive)):
    snapshot = await get_engine().scan_once()
    return {"ok": True, "plan_date": snapshot.trading_plan.plan_date if snapshot.trading_plan else None, "plan": snapshot.trading_plan}


@app.post("/api/plan/alert")
async def alert_plan(_: None = Depends(require_viewer), __: None = Depends(limit_expensive)):
    engine = get_engine()
    snapshot = await engine.serve_cached()
    plan = snapshot.trading_plan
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
async def mark_notification_read(notification_id: str, _: None = Depends(require_viewer)):
    note = await get_engine().notifications.mark_read(notification_id)
    if note is None:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "notification": note, "unread_count": get_engine().notifications.unread_count()}


@app.post("/api/notifications/read-all")
async def mark_all_notifications_read(_: None = Depends(require_viewer)):
    count = await get_engine().notifications.mark_all_read()
    return {"ok": True, "marked": count, "unread_count": 0}


@app.post("/api/scan")
async def trigger_scan(_: None = Depends(require_viewer), __: None = Depends(limit_expensive)):
    snapshot = await get_engine().ensure_fresh(force=True, wait_seconds=40.0)
    return snapshot


@app.post("/api/journal")
async def journal(signal_id: str, outcome: str, pnl: float = 0.0, notes: str = "", _: None = Depends(require_viewer)):
    row = await get_store().journal_outcome(signal_id, outcome, pnl, notes)
    return row


@app.websocket("/ws/live")
async def live_feed(ws: WebSocket):
    if not await require_viewer_ws(ws):
        return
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
