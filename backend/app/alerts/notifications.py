"""In-app notification feed with the same dedupe/cooldown rules as Telegram."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import uuid4

from app.config import Settings, get_settings
from app.models import AppNotification, MarketEvent, MarketRegime, TradeSignal, TradingPlan
from app.persistence.store import PersistenceStore, get_store


class NotificationCenter:
    def __init__(self, settings: Optional[Settings] = None, store: Optional[PersistenceStore] = None) -> None:
        self.settings = settings or get_settings()
        self.store = store or get_store()
        self._last_emitted: Dict[str, float] = {}

    def _cooled_down(self, key: str, cooldown: int) -> bool:
        last = self._last_emitted.get(key, 0.0)
        return (time.time() - last) >= cooldown

    def _mark(self, key: str) -> None:
        self._last_emitted[key] = time.time()

    async def emit(
        self,
        *,
        category: str,
        title: str,
        body: str,
        dedupe_key: str,
        cooldown: int,
        severity: str = "info",
        payload: Optional[dict] = None,
    ) -> Optional[AppNotification]:
        if not self._cooled_down(dedupe_key, cooldown):
            return None
        note = AppNotification(
            id=str(uuid4()),
            category=category,
            title=title,
            body=body,
            severity=severity,
            dedupe_key=dedupe_key,
            created_at=datetime.now(timezone.utc),
            read=False,
            payload=payload or {},
        )
        await self.store.save_notification(note)
        self._mark(dedupe_key)
        return note

    async def notify_signal(self, signal: TradeSignal) -> Optional[AppNotification]:
        if signal.confluence_score < self.settings.telegram_min_score:
            return None
        strike = f" {int(signal.strike)} {signal.option_type}" if signal.strike and signal.option_type else ""
        key = f"signal:{signal.instrument}:{signal.direction.value}:{signal.strike or 0}:{signal.ltf_trigger}"
        return await self.emit(
            category="signal",
            title=f"{signal.display_name}{strike} {signal.direction.value}",
            body=(
                f"Score {signal.confluence_score:.1f} · Entry {signal.entry:.2f} · "
                f"SL {signal.stop_loss:.2f} · T1 {signal.target_1:.2f}"
            ),
            dedupe_key=key,
            cooldown=self.settings.telegram_signal_cooldown_seconds,
            severity="high",
            payload=signal.model_dump(mode="json"),
        )

    async def notify_regime(self, regime: MarketRegime, detail: str) -> Optional[AppNotification]:
        return await self.emit(
            category="regime",
            title=f"Regime shift · {regime.value}",
            body=detail,
            dedupe_key=f"regime:{regime.value}",
            cooldown=self.settings.telegram_event_cooldown_seconds,
            severity="medium" if regime != MarketRegime.EVENT_CAUTION else "high",
            payload={"regime": regime.value, "detail": detail},
        )

    async def notify_event(self, event: MarketEvent) -> Optional[AppNotification]:
        if event.impact != "high":
            return None
        return await self.emit(
            category="event",
            title=event.title,
            body=event.summary,
            dedupe_key=f"event:{event.id}",
            cooldown=self.settings.telegram_event_cooldown_seconds,
            severity="high",
            payload=event.model_dump(mode="json"),
        )

    async def notify_plan(self, plan: TradingPlan) -> Optional[AppNotification]:
        bullish = len(plan.bullish_for_tomorrow)
        highly = len(plan.highly_bullish)
        return await self.emit(
            category="plan",
            title=f"{plan.session_label} plan · {plan.plan_date}",
            body=f"{plan.headline} · {highly} highly bullish / {bullish} bullish for tomorrow",
            dedupe_key=f"plan:{plan.plan_date}:{plan.session_label}",
            cooldown=self.settings.telegram_plan_cooldown_seconds,
            severity="medium",
            payload={"plan_id": plan.id, "plan_date": plan.plan_date, "headline": plan.headline},
        )

    def list(self, unread_only: bool = False, category: Optional[str] = None) -> List[AppNotification]:
        return self.store.list_notifications(unread_only=unread_only, category=category)

    def unread_count(self) -> int:
        return self.store.unread_notification_count()

    async def mark_read(self, notification_id: str) -> Optional[AppNotification]:
        return await self.store.mark_notification_read(notification_id)

    async def mark_all_read(self) -> int:
        return await self.store.mark_all_notifications_read()


_CENTER: Optional[NotificationCenter] = None


def get_notification_center() -> NotificationCenter:
    global _CENTER
    if _CENTER is None:
        _CENTER = NotificationCenter()
    return _CENTER
