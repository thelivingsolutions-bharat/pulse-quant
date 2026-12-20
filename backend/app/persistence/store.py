"""Supabase persistence with in-memory fallback for demo/offline mode."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.engine.fundamentals import FUNDAMENTAL_BOOK, score_fundamentals
from app.models import AppNotification, DashboardSnapshot, MarketEvent, OptionChainSnapshot, TradeSignal, TradingPlan

logger = logging.getLogger(__name__)


class PersistenceStore:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.backend = "memory"
        self._client = None
        self.snapshots: List[Dict[str, Any]] = []
        self.option_walls: List[Dict[str, Any]] = []
        self.signals: List[TradeSignal] = []
        self.outcomes: List[Dict[str, Any]] = []
        self.fundamentals: Dict[str, Dict[str, Any]] = {
            symbol: score_fundamentals(symbol).model_dump() for symbol in FUNDAMENTAL_BOOK
        }
        self.events: List[MarketEvent] = []
        self.trading_plans: List[TradingPlan] = []
        self.notifications: List[AppNotification] = []
        if self.settings.supabase_configured:
            self._init_supabase()

    def _init_supabase(self) -> None:
        try:
            from supabase import create_client

            key = self.settings.supabase_service_role_key or self.settings.supabase_anon_key
            self._client = create_client(self.settings.supabase_url, key)
            self.backend = "supabase"
            logger.info("Supabase persistence enabled")
        except Exception as exc:
            logger.warning("Supabase init failed, using in-memory store: %s", exc)
            self._client = None
            self.backend = "memory"

    def _insert(self, table: str, payload: Dict[str, Any] | List[Dict[str, Any]]) -> None:
        if not self._client:
            return
        try:
            self._client.table(table).insert(payload).execute()
        except Exception as exc:
            logger.warning("Supabase insert into %s failed: %s", table, exc)

    async def save_snapshot(self, snapshot: DashboardSnapshot) -> None:
        row = {
            "generated_at": snapshot.generated_at.isoformat(),
            "data_status": snapshot.data_status.value,
            "regime": snapshot.regime.value,
            "payload": snapshot.model_dump(mode="json"),
        }
        self.snapshots.append(row)
        self.snapshots = self.snapshots[-200:]
        self._insert("market_snapshots", row)

    async def save_option_walls(self, chain: OptionChainSnapshot) -> None:
        row = {
            "underlying": chain.underlying,
            "spot": chain.spot,
            "expiry": chain.expiry,
            "pcr": chain.pcr,
            "max_pain": chain.max_pain,
            "call_wall": chain.call_wall,
            "put_wall": chain.put_wall,
            "atm_iv": chain.atm_iv,
            "iv_skew": chain.iv_skew,
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }
        self.option_walls.append(row)
        self.option_walls = self.option_walls[-400:]
        self._insert("option_chain_walls", row)

    async def save_signals(self, signals: List[TradeSignal]) -> None:
        for signal in signals:
            if any(existing.id == signal.id for existing in self.signals):
                continue
            self.signals.append(signal)
            self._insert(
                "signals",
                {
                    "id": signal.id,
                    "category": signal.category.value,
                    "instrument": signal.instrument,
                    "direction": signal.direction.value,
                    "strike": signal.strike,
                    "entry": signal.entry,
                    "stop_loss": signal.stop_loss,
                    "target_1": signal.target_1,
                    "target_2": signal.target_2,
                    "target_3": signal.target_3,
                    "risk_reward": signal.risk_reward,
                    "confluence_score": signal.confluence_score,
                    "payload": signal.model_dump(mode="json"),
                    "generated_at": signal.generated_at.isoformat(),
                    "status": signal.status,
                },
            )
        self.signals = self.signals[-300:]

    async def save_events(self, events: List[MarketEvent]) -> None:
        self.events = events
        for event in events:
            self._insert(
                "news_events",
                {
                    "id": event.id,
                    "title": event.title,
                    "category": event.category,
                    "impact": event.impact,
                    "scheduled_at": event.scheduled_at.isoformat(),
                    "symbols": event.symbols,
                    "summary": event.summary,
                    "gating": event.gating,
                },
            )

    async def save_trading_plan(self, plan: TradingPlan) -> None:
        self.trading_plans.append(plan)
        self.trading_plans = self.trading_plans[-60:]
        self._insert(
            "trading_plans",
            {
                "id": plan.id,
                "plan_date": plan.plan_date,
                "session_label": plan.session_label,
                "headline": plan.headline,
                "institutional_regime": plan.institutional_bias.regime,
                "institutional_score": plan.institutional_bias.score,
                "payload": plan.model_dump(mode="json"),
                "generated_at": plan.generated_at.isoformat(),
            },
        )

    def latest_trading_plan(self) -> Optional[TradingPlan]:
        return self.trading_plans[-1] if self.trading_plans else None

    async def save_notification(self, note: AppNotification) -> None:
        self.notifications.append(note)
        self.notifications = self.notifications[-300:]
        self._insert(
            "notifications",
            {
                "id": note.id,
                "category": note.category,
                "title": note.title,
                "body": note.body,
                "severity": note.severity,
                "dedupe_key": note.dedupe_key,
                "read": note.read,
                "payload": note.payload,
                "created_at": note.created_at.isoformat(),
            },
        )

    def list_notifications(self, unread_only: bool = False, category: Optional[str] = None) -> List[AppNotification]:
        rows = list(reversed(self.notifications))
        if unread_only:
            rows = [row for row in rows if not row.read]
        if category:
            rows = [row for row in rows if row.category == category]
        return rows[:80]

    def unread_notification_count(self) -> int:
        return sum(1 for row in self.notifications if not row.read)

    async def mark_notification_read(self, notification_id: str) -> Optional[AppNotification]:
        for idx, row in enumerate(self.notifications):
            if row.id == notification_id:
                updated = row.model_copy(update={"read": True})
                self.notifications[idx] = updated
                if self._client:
                    try:
                        self._client.table("notifications").update({"read": True}).eq("id", notification_id).execute()
                    except Exception as exc:
                        logger.warning("Supabase notification update failed: %s", exc)
                return updated
        return None

    async def mark_all_notifications_read(self) -> int:
        count = 0
        for idx, row in enumerate(self.notifications):
            if not row.read:
                self.notifications[idx] = row.model_copy(update={"read": True})
                count += 1
        if self._client and count:
            try:
                self._client.table("notifications").update({"read": True}).eq("read", False).execute()
            except Exception as exc:
                logger.warning("Supabase mark-all notifications failed: %s", exc)
        return count

    async def journal_outcome(self, signal_id: str, outcome: str, pnl: float, notes: str = "") -> Dict[str, Any]:
        row = {
            "signal_id": signal_id,
            "outcome": outcome,
            "pnl": pnl,
            "notes": notes,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        self.outcomes.append(row)
        self._insert("signal_outcomes", row)
        return row

    def latest_signals(self, category: Optional[str] = None) -> List[TradeSignal]:
        rows = self.signals
        if category:
            rows = [s for s in rows if s.category.value == category]
        return list(reversed(rows[-50:]))


_STORE: Optional[PersistenceStore] = None


def get_store() -> PersistenceStore:
    global _STORE
    if _STORE is None:
        _STORE = PersistenceStore()
    return _STORE
