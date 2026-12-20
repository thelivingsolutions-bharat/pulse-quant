"""Asynchronous backend scanning engine."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import List, Optional

from app.alerts.telegram import TelegramAlerter
from app.config import Settings, get_settings
from app.engine.breadth import compute_breadth, rank_sectors
from app.engine.events import demo_events, market_event_caution
from app.engine.indicators import adx, last_valid
from app.engine.scoring import score_setup
from app.models import (
    DashboardSnapshot,
    DataStatus,
    MarketRegime,
    MarketStripItem,
    SectorSnapshot,
    SignalCategory,
    TradeSignal,
)
from app.persistence.store import PersistenceStore, get_store
from app.providers.base import MarketDataProvider
from app.providers.demo import DemoMarketDataProvider
from app.providers.upstox import UpstoxMarketDataProvider
from app.universe import DISPLAY_NAMES, NIFTY_50, SECTOR_INDICES, parent_sector

logger = logging.getLogger(__name__)


class ScanEngine:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        provider: Optional[MarketDataProvider] = None,
        store: Optional[PersistenceStore] = None,
        alerter: Optional[TelegramAlerter] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.demo = DemoMarketDataProvider()
        if provider is not None:
            self.provider = provider
        elif self.settings.use_live_market_data:
            self.provider = UpstoxMarketDataProvider(self.settings, fallback=self.demo)
        else:
            self.provider = self.demo
        self.store = store or get_store()
        self.alerter = alerter or TelegramAlerter(self.settings)
        self.latest: Optional[DashboardSnapshot] = None
        self._lock = asyncio.Lock()
        self._running = False
        self.last_error: Optional[str] = None
        self.scan_count = 0

    async def _candles(self, symbol: str, timeframe: str, limit: int = 120):
        return await self.provider.get_candles(symbol, timeframe, limit)

    async def scan_once(self) -> DashboardSnapshot:
        async with self._lock:
            if isinstance(self.provider, DemoMarketDataProvider):
                self.provider.advance()
            elif isinstance(self.provider, UpstoxMarketDataProvider):
                self.provider.fallback.advance()

            events = demo_events()
            strip_symbols = ["NIFTY", "SENSEX", "BANKNIFTY", "INDIAVIX", "CRUDEOIL"]
            quotes = await self.provider.get_quotes(strip_symbols + NIFTY_50)
            nifty = quotes["NIFTY"]
            constituents = [quotes[s] for s in NIFTY_50]
            breadth = compute_breadth(constituents)

            sectors: List[SectorSnapshot] = []
            for code, name in SECTOR_INDICES:
                try:
                    q = await self.provider.get_quote(code)
                    sectors.append(
                        SectorSnapshot(
                            symbol=code,
                            name=name,
                            ltp=q.ltp,
                            change_pct=q.change_pct,
                            momentum=q.change_pct,
                        )
                    )
                except Exception:
                    continue
            sectors = rank_sectors(sectors)

            nifty_chain = await self.provider.get_option_chain("NIFTY")
            sensex_chain = await self.provider.get_option_chain("SENSEX")

            nifty_15 = await self._candles("NIFTY", "15m", 90)
            if len(nifty_15) >= 30:
                adx_val = last_valid(
                    adx(
                        [c.high for c in nifty_15],
                        [c.low for c in nifty_15],
                        [c.close for c in nifty_15],
                    )["adx"]
                ) or 0.0
            else:
                adx_val = 0.0

            if market_event_caution(events):
                regime = MarketRegime.EVENT_CAUTION
                regime_detail = "High-impact event window — scanner gating noisy pre-event setups"
            elif adx_val >= 22:
                regime = MarketRegime.TRENDING
                regime_detail = f"Nifty 15m ADX {adx_val:.1f} with breadth {breadth.weighted_breadth:+.2f}"
            else:
                regime = MarketRegime.CHOPPY
                regime_detail = f"Nifty 15m ADX {adx_val:.1f} — chop filter active"

            signals: List[TradeSignal] = []
            threshold = self.settings.signal_score_threshold

            async def evaluate(symbol: str, category: SignalCategory, chain=None, display=None):
                prev = await self.provider.get_previous_day(symbol)
                quote = quotes.get(symbol) or await self.provider.get_quote(symbol)
                signal = score_setup(
                    category=category,
                    instrument=symbol,
                    display_name=display or DISPLAY_NAMES.get(symbol, symbol),
                    candles_1=await self._candles(symbol, "1m", 90),
                    candles_3=await self._candles(symbol, "3m", 90),
                    candles_5=await self._candles(symbol, "5m", 90),
                    candles_15=await self._candles(symbol, "15m", 90),
                    candles_30=await self._candles(symbol, "30m", 80),
                    prev_high=prev["high"],
                    prev_low=prev["low"],
                    prev_close=prev["close"],
                    breadth=breadth,
                    sectors=sectors,
                    nifty_change_pct=nifty.change_pct,
                    stock_change_pct=quote.change_pct,
                    option_chain=chain,
                    events=events,
                    threshold=threshold,
                )
                if signal:
                    signals.append(signal)

            await evaluate("NIFTY", SignalCategory.NIFTY_OPTIONS, nifty_chain, "Nifty 50")
            await evaluate("SENSEX", SignalCategory.SENSEX_OPTIONS, sensex_chain, "Sensex")
            await evaluate("CRUDEOIL", SignalCategory.CRUDE_OIL, None, "MCX Crude Oil")

            # Scan liquid movers: top relative strength names plus a liquid core.
            movers = sorted(constituents, key=lambda q: abs(q.change_pct), reverse=True)[:12]
            core = ["HDFCBANK", "RELIANCE", "ICICIBANK", "INFY", "SBIN", "BHARTIARTL", "TATAMOTORS", "M&M"]
            scanned = []
            for quote in movers:
                if quote.symbol not in scanned:
                    scanned.append(quote.symbol)
            for symbol in core:
                if symbol not in scanned:
                    scanned.append(symbol)
            for symbol in scanned:
                await evaluate(symbol, SignalCategory.INTRADAY_STOCKS, None, symbol)

            signals.sort(key=lambda s: s.confluence_score, reverse=True)
            data_status = DataStatus.LIVE if getattr(self.provider, "status", "demo") == "live" else DataStatus.DEMO

            snapshot = DashboardSnapshot(
                generated_at=datetime.now(timezone.utc),
                data_status=data_status,
                regime=regime,
                regime_detail=regime_detail,
                market_strip=[
                    MarketStripItem(
                        symbol=symbol,
                        name=DISPLAY_NAMES[symbol],
                        ltp=quotes[symbol].ltp,
                        change=quotes[symbol].change,
                        change_pct=quotes[symbol].change_pct,
                    )
                    for symbol in strip_symbols
                ],
                breadth=breadth,
                sectors=sectors,
                nifty_options=nifty_chain,
                sensex_options=sensex_chain,
                signals=signals,
                events=events,
                scanner_meta={
                    "scan_count": self.scan_count + 1,
                    "threshold": threshold,
                    "persistence": self.store.backend,
                    "telegram": self.alerter.enabled,
                    "universe": len(NIFTY_50),
                    "parent_sector_example": parent_sector("HDFCBANK"),
                },
            )

            await self.store.save_snapshot(snapshot)
            await self.store.save_option_walls(nifty_chain)
            await self.store.save_option_walls(sensex_chain)
            await self.store.save_signals(signals)
            await self.store.save_events(events)

            if self.latest is None or self.latest.regime != regime:
                await self.alerter.dispatch_regime(regime, regime_detail)
            for signal in signals:
                await self.alerter.dispatch_signal(signal)
            for event in events:
                if event.impact == "high":
                    await self.alerter.dispatch_event(event)

            self.latest = snapshot
            self.scan_count += 1
            self.last_error = None
            logger.info("Scan %s complete: %s signals, regime=%s", self.scan_count, len(signals), regime.value)
            return snapshot

    async def run_forever(self) -> None:
        self._running = True
        while self._running:
            try:
                await self.scan_once()
            except Exception as exc:
                self.last_error = str(exc)
                logger.exception("Scan failed: %s", exc)
            await asyncio.sleep(self.settings.scan_interval_seconds)

    def stop(self) -> None:
        self._running = False


_ENGINE: Optional[ScanEngine] = None


def get_engine() -> ScanEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = ScanEngine()
    return _ENGINE
