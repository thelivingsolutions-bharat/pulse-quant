"""Asynchronous backend scanning engine."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import List, Optional

from app.alerts.notifications import NotificationCenter, get_notification_center
from app.alerts.telegram import TelegramAlerter
from app.config import Settings, get_settings
from app.engine.breadth import compute_breadth, rank_sectors
from app.engine.events import demo_events, market_event_caution
from app.engine.indicators import adx, last_valid
from app.engine.plan import generate_trading_plan
from app.engine.scoring import score_setup
from app.providers.deals import DemoDealDataProvider, HttpDealDataProvider
from app.providers.flows import DemoFlowDataProvider, HttpFlowDataProvider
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
        notifications: Optional[NotificationCenter] = None,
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
        self.notifications = notifications or NotificationCenter(self.settings, self.store)
        self.flow_provider = (
            HttpFlowDataProvider(self.settings.fii_dii_url) if self.settings.fii_dii_url else DemoFlowDataProvider()
        )
        self.deal_provider = (
            HttpDealDataProvider(self.settings.bulk_deals_url) if self.settings.bulk_deals_url else DemoDealDataProvider()
        )
        self.latest: Optional[DashboardSnapshot] = None
        self.latest_plan = None
        self._lock = asyncio.Lock()
        self._ready = asyncio.Event()
        self._running = False
        self._scan_task: Optional[asyncio.Task] = None
        self.last_error: Optional[str] = None
        self.scan_count = 0

    async def _candles(self, symbol: str, timeframe: str, limit: int = 120):
        return await self.provider.get_candles(symbol, timeframe, limit)

    def snapshot_is_stale(self) -> bool:
        if self.latest is None:
            return True
        age = (datetime.now(timezone.utc) - self.latest.generated_at).total_seconds()
        return age >= max(5, self.settings.scan_interval_seconds)

    async def ensure_fresh(self) -> DashboardSnapshot:
        if self.latest is not None:
            return self.latest
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=4.0)
        except asyncio.TimeoutError:
            pass
        if self.latest is not None:
            return self.latest
        return await self.publish_demo_placeholder()

    async def publish_demo_placeholder(self) -> DashboardSnapshot:
        live_provider = self.provider
        self.provider = self.demo
        try:
            snapshot = await self.scan_once()
        finally:
            self.provider = live_provider
        if self.settings.use_live_market_data and self.latest is snapshot:
            snapshot.data_status = DataStatus.DEMO
            snapshot.data_reason = "Waiting for Upstox; showing demo until live data arrives"
            self.latest = snapshot
        return snapshot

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
            provider_status = getattr(self.provider, "status", "demo")
            if provider_status == "live":
                data_status = DataStatus.LIVE
            elif provider_status == "eod":
                data_status = DataStatus.EOD
            else:
                data_status = DataStatus.DEMO
            data_reason = getattr(self.provider, "status_reason", "Demo simulation data")
            plan = await generate_trading_plan(
                provider=self.provider,
                flow_provider=self.flow_provider,
                deal_provider=self.deal_provider,
                quotes=quotes,
                sectors=sectors,
                nifty_chain=nifty_chain,
                sensex_chain=sensex_chain,
                events=events,
                data_status=data_status,
            )

            snapshot = DashboardSnapshot(
                generated_at=datetime.now(timezone.utc),
                data_status=data_status,
                data_reason=data_reason,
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
                trading_plan=plan,
                notifications=self.notifications.list(),
                unread_count=self.notifications.unread_count(),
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
            await self.store.save_trading_plan(plan)
            self.latest_plan = plan

            if self.latest is None or self.latest.regime != regime:
                await self.alerter.dispatch_regime(regime, regime_detail)
                await self.notifications.notify_regime(regime, regime_detail)
            for signal in signals:
                await self.alerter.dispatch_signal(signal)
                await self.notifications.notify_signal(signal)
            for event in events:
                if event.impact == "high":
                    await self.alerter.dispatch_event(event)
                    await self.notifications.notify_event(event)
            await self.notifications.notify_plan(plan)
            snapshot.notifications = self.notifications.list()
            snapshot.unread_count = self.notifications.unread_count()

            self.latest = snapshot
            self._ready.set()
            self.scan_count += 1
            self.last_error = None
            logger.info("Scan %s complete: %s signals, regime=%s", self.scan_count, len(signals), regime.value)
            return snapshot

    async def run_forever(self) -> None:
        self._running = True
        if self.latest is None and self.settings.use_live_market_data:
            try:
                await self.publish_demo_placeholder()
            except Exception:
                logger.exception("Demo placeholder scan failed")
        while self._running:
            try:
                await asyncio.wait_for(self.scan_once(), timeout=90.0)
            except Exception as exc:
                self.last_error = "Scan failed"
                logger.exception("Scan failed: %s", type(exc).__name__)
            await asyncio.sleep(self.settings.scan_interval_seconds)

    def stop(self) -> None:
        self._running = False


_ENGINE: Optional[ScanEngine] = None


def get_engine() -> ScanEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = ScanEngine()
    return _ENGINE
