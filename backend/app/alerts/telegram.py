"""Telegram alert dispatcher with deduplication and cooldowns."""

from __future__ import annotations

import logging
import time
from typing import Dict, Optional

import httpx

from app.config import Settings, get_settings
from app.models import MarketEvent, MarketRegime, TradeSignal

logger = logging.getLogger(__name__)


class TelegramAlerter:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._last_sent: Dict[str, float] = {}
        self.enabled = self.settings.telegram_configured

    def _cooled_down(self, key: str, cooldown: int) -> bool:
        last = self._last_sent.get(key, 0.0)
        return (time.time() - last) >= cooldown

    def _mark(self, key: str) -> None:
        self._last_sent[key] = time.time()

    def format_signal(self, signal: TradeSignal) -> str:
        strike = f" {int(signal.strike)} {signal.option_type}" if signal.strike and signal.option_type else ""
        reasons = "\n".join(f"• {reason}" for reason in signal.reasons[:6])
        return (
            f"<b>PULSE QUANT</b>  ·  high-conviction\n"
            f"<b>{signal.display_name}{strike}</b>  {signal.direction.value}\n"
            f"Score <b>{signal.confluence_score:.1f}</b>  ·  R:R {signal.risk_reward:.2f}\n"
            f"HTF {signal.htf_bias}  ·  LTF {signal.ltf_trigger}\n\n"
            f"Entry <code>{signal.entry:.2f}</code>\n"
            f"SL <code>{signal.stop_loss:.2f}</code>\n"
            f"T1 <code>{signal.target_1:.2f}</code>  T2 <code>{signal.target_2:.2f}</code>  T3 <code>{signal.target_3:.2f}</code>\n\n"
            f"{reasons}"
        )

    async def send_text(self, text: str) -> bool:
        if not self.enabled:
            logger.debug("Telegram disabled; skip send")
            return False
        url = f"https://api.telegram.org/bot{self.settings.telegram_bot_token}/sendMessage"
        payload = {
            "chat_id": self.settings.telegram_chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(url, json=payload)
                response.raise_for_status()
            return True
        except Exception as exc:
            logger.warning("Telegram send failed: %s", exc)
            return False

    async def dispatch_signal(self, signal: TradeSignal) -> bool:
        if signal.confluence_score < self.settings.telegram_min_score:
            return False
        key = f"signal:{signal.instrument}:{signal.direction.value}:{signal.strike or 0}:{signal.ltf_trigger}"
        if not self._cooled_down(key, self.settings.telegram_signal_cooldown_seconds):
            return False
        sent = await self.send_text(self.format_signal(signal))
        if sent or not self.enabled:
            self._mark(key)
        return sent

    async def dispatch_regime(self, regime: MarketRegime, detail: str) -> bool:
        key = f"regime:{regime.value}"
        if not self._cooled_down(key, self.settings.telegram_event_cooldown_seconds):
            return False
        sent = await self.send_text(f"<b>PULSE QUANT</b>  ·  regime\n<b>{regime.value}</b>\n{detail}")
        if sent or not self.enabled:
            self._mark(key)
        return sent

    async def dispatch_event(self, event: MarketEvent) -> bool:
        key = f"event:{event.id}"
        if not self._cooled_down(key, self.settings.telegram_event_cooldown_seconds):
            return False
        text = (
            f"<b>PULSE QUANT</b>  ·  event radar\n"
            f"<b>{event.title}</b>  [{event.impact.upper()}]\n"
            f"{event.summary}"
        )
        sent = await self.send_text(text)
        if sent or not self.enabled:
            self._mark(key)
        return sent
