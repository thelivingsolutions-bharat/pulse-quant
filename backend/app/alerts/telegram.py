"""Telegram alert dispatcher with deduplication and cooldowns."""

from __future__ import annotations

import logging
import time
from typing import Dict, Optional

import httpx

from app.config import Settings, get_settings
from app.models import MarketEvent, MarketRegime, TradeSignal, TradingPlan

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

    def format_trading_plan(self, plan: TradingPlan) -> str:
        flow = plan.institutional_flow
        bias = plan.institutional_bias
        index_lines = []
        for item in plan.index_plans:
            index_lines.append(
                f"<b>{item.display_name}</b> {item.primary_bias}\n"
                f"Bullish above <code>{item.bullish_above:.2f}</code> · Bearish below <code>{item.bearish_below:.2f}</code>\n"
                f"Invalidation <code>{item.invalidation:.2f}</code> · {item.preferred_strategy}"
            )
        bull_lines = []
        for row in plan.bullish_for_tomorrow[:8]:
            bull_lines.append(
                f"• <b>{row.symbol}</b> {row.tier} · score {row.score:.1f}\n"
                f"  Trigger <code>{row.entry_trigger:.2f}</code> SL <code>{row.stop_loss:.2f}</code> "
                f"T1 <code>{row.target_1:.2f}</code> T2 <code>{row.target_2:.2f}</code>\n"
                f"  {row.option_setup} · {row.deal_setup} · {row.technical_setup}"
            )
        if not bull_lines:
            bull_lines.append("• No Highly Bullish / Bullish names cleared the confluence screen")
        bear_lines = [
            f"• {row.symbol} {row.tier} · trigger {row.entry_trigger:.2f}"
            for row in (plan.highly_bearish + plan.bearish)[:4]
        ]
        catalysts = "\n".join(f"• {event.title}" for event in plan.overnight_catalysts[:5])
        bear_block = ""
        if bear_lines:
            bear_block = "<b>Bearish / Highly Bearish</b>\n" + "\n".join(bear_lines) + "\n\n"
        return (
            f"<b>PULSE QUANT</b>  ·  {plan.session_label} plan\n"
            f"<b>{plan.plan_date}</b>  ·  {bias.regime}  ·  score {bias.score:.1f}\n"
            f"{bias.narrative}\n\n"
            f"FII cash <code>{flow.fii_cash_net:.0f}</code> Cr · DII cash <code>{flow.dii_cash_net:.0f}</code> Cr\n"
            f"FII idx fut long ratio <code>{flow.fii_index_fut_long_ratio:.2f}</code> "
            f"({flow.fii_index_fut_long_ratio_change:+.3f})\n\n"
            f"<b>Index game plan</b>\n" + "\n\n".join(index_lines) + "\n\n"
            f"<b>Highly Bullish / Bullish for Tomorrow</b>\n" + "\n".join(bull_lines) + "\n\n"
            + bear_block
            + f"<b>Overnight catalysts</b>\n{catalysts}"
        )

    async def dispatch_trading_plan(self, plan: TradingPlan) -> bool:
        key = f"plan:{plan.plan_date}:{plan.session_label}"
        if not self._cooled_down(key, self.settings.telegram_plan_cooldown_seconds):
            return False
        sent = await self.send_text(self.format_trading_plan(plan))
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
