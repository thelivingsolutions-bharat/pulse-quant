"""Asynchronous backend scanning engine."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from app.alerts.notifications import NotificationCenter, get_notification_center
from app.alerts.telegram import TelegramAlerter
from app.config import Settings, get_settings
from app.engine.breadth import compute_breadth, rank_sectors
from app.engine.events import demo_events, market_event_caution
from app.engine.indicators import adx, last_valid
from app.engine.plan import generate_baseline_plan, generate_trading_plan
from app.engine.scoring import score_setup
from app.providers.deals import DemoDealDataProvider, HttpDealDataProvider
from app.providers.flows import DemoFlowDataProvider, HttpFlowDataProvider
from app.market_hours import is_cash_market_open, session_date_label
from app.models import (
    BreadthSnapshot,
    DashboardSnapshot,
    DataStatus,
    MarketRegime,
    MarketStripItem,
    OptionChainSnapshot,
    Quote,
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
IST = timezone(timedelta(hours=5, minutes=30))
WAITING_FOR_UPSTOX = "Waiting for Upstox; showing demo until live data arrives"
FETCHING_UPSTOX = "Fetching live Upstox quotes…"
SCAN_BUDGET_SECONDS = 40.0
EOD_CACHE_SECONDS = 20 * 60
STRIP_SYMBOLS = ["NIFTY", "SENSEX", "BANKNIFTY", "INDIAVIX", "CRUDEOIL"]
SNAPSHOT_CACHE_PATHS = (
    Path("/tmp/pulse-quant-last-real-snapshot.json"),
    Path(__file__).resolve().parents[3] / "data" / "cache" / "last-real-snapshot.json",
)


class ScanEngine:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        provider: Optional[MarketDataProvider] = None,
        store: Optional[PersistenceStore] = None,
        alerter: Optional[TelegramAlerter] = None,
        notifications: Optional[NotificationCenter] = None,
        restore_cache: bool = False,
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
        self.last_attempt_at: Optional[datetime] = None
        self._live_attempted = False
        self._placeholder_scan = False
        self._fast_ready = asyncio.Event()
        self.hydrate_stage = "idle"
        self.last_timeout = ""
        self._retry_task: Optional[asyncio.Task] = None
        if restore_cache and self.settings.use_live_market_data:
            self._restore_cached_snapshot()

    async def _candles(self, symbol: str, timeframe: str, limit: int = 120):
        return await self.provider.get_candles(symbol, timeframe, limit)

    def snapshot_is_stale(self) -> bool:
        if self.latest is None:
            return True
        age = (datetime.now(timezone.utc) - self.latest.generated_at).total_seconds()
        if self.latest.data_status == DataStatus.EOD and self._has_real_prices():
            return age >= EOD_CACHE_SECONDS
        return age >= max(5, self.settings.scan_interval_seconds)

    def last_attempt_ist(self) -> Optional[str]:
        if self.last_attempt_at is None:
            return None
        return self.last_attempt_at.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")

    def snapshot_waiting(self) -> bool:
        return self.latest is None or WAITING_FOR_UPSTOX in (self.latest.data_reason or "")

    def _empty_chain(self, underlying: str) -> OptionChainSnapshot:
        return OptionChainSnapshot(
            underlying=underlying,
            spot=0.0,
            expiry="",
            pcr=0.0,
            max_pain=0.0,
            atm_iv=0.0,
            iv_skew=0.0,
            call_wall=0.0,
            put_wall=0.0,
            india_vix=0.0,
            vix_regime="unknown",
        )

    def loading_snapshot(self, reason: str = FETCHING_UPSTOX) -> DashboardSnapshot:
        return DashboardSnapshot(
            generated_at=datetime.now(timezone.utc),
            data_status=DataStatus.DEMO,
            data_reason=reason,
            regime=MarketRegime.CHOPPY,
            regime_detail=reason,
            market_strip=[],
            breadth=BreadthSnapshot(
                advances=0,
                declines=0,
                unchanged=0,
                advance_decline_ratio=0.0,
                weighted_breadth=0.0,
            ),
            sectors=[],
            nifty_options=self._empty_chain("NIFTY"),
            sensex_options=self._empty_chain("SENSEX"),
            signals=[],
            events=[],
            trading_plan=None,
        )

    def _restore_cached_snapshot(self) -> None:
        for path in SNAPSHOT_CACHE_PATHS:
            try:
                if not path.exists():
                    continue
                payload = json.loads(path.read_text())
                snapshot = DashboardSnapshot.model_validate(payload)
                if snapshot.data_status in {DataStatus.LIVE, DataStatus.EOD} and snapshot.market_strip:
                    snapshot.data_reason = "Showing last real Upstox snapshot while refreshing"
                    self.latest = snapshot
                    self.latest_plan = snapshot.trading_plan
                    self._ready.set()
                    return
            except Exception:
                logger.warning("Could not restore cached Upstox snapshot from %s", path)

    def _save_cached_snapshot(self, snapshot: DashboardSnapshot) -> None:
        if snapshot.data_status not in {DataStatus.LIVE, DataStatus.EOD} or not snapshot.market_strip:
            return
        payload = snapshot.model_dump(mode="json")
        for path in SNAPSHOT_CACHE_PATHS:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(payload))
            except Exception:
                logger.warning("Could not cache Upstox snapshot to %s", path)

    def _has_real_prices(self) -> bool:
        return bool(self.latest and self.latest.market_strip and self.latest.data_status in {DataStatus.LIVE, DataStatus.EOD})

    async def publish_fast_quotes(self) -> Dict[str, Quote]:
        if not isinstance(self.provider, UpstoxMarketDataProvider):
            return {}
        self.hydrate_stage = "quotes"
        quotes = await self.provider.get_quotes(STRIP_SYMBOLS)
        missing = [symbol for symbol in STRIP_SYMBOLS if symbol not in quotes]
        if missing:
            self.last_timeout = self.provider.status_reason or "Upstox quotes timeout"
            raise RuntimeError(self.last_timeout)
        stock_quotes = await self.provider.get_quotes(list(NIFTY_50))
        quotes.update(stock_quotes)
        sector_codes = [code for code, _name in SECTOR_INDICES]
        try:
            quotes.update(await self.provider.get_quotes(sector_codes))
        except Exception:
            logger.warning("Sector quotes unavailable during stage 1")
        strip = [
            MarketStripItem(
                symbol=symbol,
                name=DISPLAY_NAMES[symbol],
                ltp=quotes[symbol].ltp,
                change=quotes[symbol].change,
                change_pct=quotes[symbol].change_pct,
            )
            for symbol in STRIP_SYMBOLS
        ]
        constituents = [quotes[symbol] for symbol in NIFTY_50 if symbol in quotes]
        breadth = compute_breadth(constituents) if constituents else self.loading_snapshot().breadth
        sectors = rank_sectors(
            [
                SectorSnapshot(
                    symbol=code,
                    name=name,
                    ltp=quotes[code].ltp,
                    change_pct=quotes[code].change_pct,
                    momentum=quotes[code].change_pct,
                )
                for code, name in SECTOR_INDICES
                if code in quotes
            ]
        )
        status = DataStatus.LIVE if is_cash_market_open() else DataStatus.EOD
        reason = "Live Upstox quotes" if status == DataStatus.LIVE else f"EOD · {session_date_label()}"
        plan = None
        if constituents and all(symbol in quotes for symbol in ("NIFTY", "SENSEX", "BANKNIFTY", "CRUDEOIL")):
            try:
                plan = await generate_baseline_plan(quotes=quotes, sectors=sectors, data_status=status)
            except Exception:
                logger.exception("Baseline trading plan failed")
        snapshot = self.latest if self.latest is not None else self.loading_snapshot(reason)
        snapshot.generated_at = datetime.now(timezone.utc)
        snapshot.data_status = status
        snapshot.data_reason = reason
        snapshot.session_date = session_date_label()
        snapshot.market_strip = strip
        snapshot.breadth = breadth
        snapshot.sectors = sectors
        if plan is not None:
            snapshot.trading_plan = plan
            self.latest_plan = plan
        snapshot.regime_detail = reason
        self.latest = snapshot
        self.last_timeout = ""
        self._fast_ready.set()
        self._ready.set()
        return quotes

    def kick_refresh(self) -> None:
        if self._scan_task is None or self._scan_task.done():
            self._scan_task = asyncio.create_task(self._bounded_scan())

    async def serve_cached(self) -> DashboardSnapshot:
        """Return the latest snapshot immediately and refresh in the background."""
        if self.latest is None:
            if self.settings.use_live_market_data:
                self.latest = self.loading_snapshot()
            else:
                try:
                    await asyncio.wait_for(self._ready.wait(), timeout=0.2)
                except asyncio.TimeoutError:
                    pass
                if self.latest is None:
                    await self.publish_demo_placeholder()
        if self.settings.use_live_market_data and (
            not self._has_real_prices() or self.snapshot_is_stale() or self.snapshot_waiting()
        ):
            self.kick_refresh()
        if self.latest is None:
            return self.loading_snapshot()
        return self.latest

    async def ensure_fresh(self, force: bool = False, wait_seconds: float = 8.0) -> DashboardSnapshot:
        if self.settings.use_live_market_data:
            if self.latest is None:
                self.latest = self.loading_snapshot()
            if force or not self._has_real_prices() or self.snapshot_is_stale() or self.snapshot_waiting():
                self.last_attempt_at = datetime.now(timezone.utc)
                await self.refresh_now(wait_seconds=40.0 if force else min(wait_seconds, 3.0))
            if self.latest is None:
                self.latest = self.loading_snapshot(self.last_error or FETCHING_UPSTOX)
            return self.latest
        if self.latest is None:
            try:
                await asyncio.wait_for(self._ready.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                pass
            if self.latest is None:
                await self.publish_demo_placeholder()
        if self.latest is None:
            return await self.publish_demo_placeholder()
        return self.latest

    async def refresh_now(self, wait_seconds: float = 40.0) -> DashboardSnapshot:
        if self._scan_task is None or self._scan_task.done():
            self._scan_task = asyncio.create_task(self._bounded_scan())
        try:
            await asyncio.wait_for(asyncio.shield(self._scan_task), timeout=wait_seconds)
        except asyncio.TimeoutError:
            logger.warning("Live scan still running after %.1fs", wait_seconds)
        if self.latest is None:
            if self.settings.use_live_market_data:
                self.latest = self.loading_snapshot(self.last_error or FETCHING_UPSTOX)
                return self.latest
            return await self.publish_demo_placeholder()
        return self.latest

    async def _bounded_scan(self) -> DashboardSnapshot:
        self.last_attempt_at = datetime.now(timezone.utc)
        try:
            if self.settings.use_live_market_data:
                try:
                    await self.publish_fast_quotes()
                except Exception as exc:
                    reason = "Upstox quotes timeout (retrying…)" if isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException)) or "timeout" in str(exc).lower() else (
                        self.provider.status_reason if isinstance(self.provider, UpstoxMarketDataProvider) else "Upstox quotes failed"
                    )
                    self.last_timeout = reason
                    self.hydrate_stage = "quotes"
                    self.note_attempt_failure(reason)
                    self._schedule_quote_retry()
                    if self.latest is None:
                        self.latest = self.loading_snapshot(reason)
                    return self.latest
            self.hydrate_stage = "enrichment"
            try:
                snapshot = await asyncio.wait_for(self.scan_once(), timeout=SCAN_BUDGET_SECONDS)
            except Exception as exc:
                if self._has_real_prices() and self.latest is not None:
                    detail = "Upstox enrichment timeout" if isinstance(exc, asyncio.TimeoutError) else "Upstox enrichment incomplete"
                    self.last_timeout = detail
                    self.latest.data_reason = f"{self.latest.data_reason}; {detail}"
                    self._live_attempted = True
                    logger.warning("Stage 2 enrichment failed: %s", type(exc).__name__)
                    return self.latest
                raise
            self._live_attempted = True
            self.hydrate_stage = "ready"
            return snapshot
        except Exception as exc:
            self._live_attempted = True
            reason = "Upstox scan timed out" if isinstance(exc, asyncio.TimeoutError) else "Upstox scan failed"
            if isinstance(self.provider, UpstoxMarketDataProvider) and str(self.provider.status_reason).startswith("Upstox"):
                reason = self.provider.status_reason
            self.note_attempt_failure(reason)
            logger.exception("Scan failed: %s", type(exc).__name__)
            if self.latest is None:
                if self.settings.use_live_market_data:
                    self.latest = self.loading_snapshot(reason)
                    return self.latest
                return await self.publish_demo_placeholder()
            return self.latest

    def note_attempt_failure(self, reason: str) -> None:
        self.last_error = reason
        self.last_attempt_at = datetime.now(timezone.utc)
        if isinstance(self.provider, UpstoxMarketDataProvider):
            self.provider.mark_fallback(reason)
        if self.latest is None:
            return
        self.latest.generated_at = self.last_attempt_at
        if self._has_real_prices():
            self.latest.data_reason = reason
        else:
            self.latest.data_status = DataStatus.DEMO
            self.latest.data_reason = reason

    async def publish_demo_placeholder(self) -> DashboardSnapshot:
        if self.settings.use_live_market_data:
            if self.latest is None:
                self.latest = self.loading_snapshot(self.last_error or FETCHING_UPSTOX)
            return self.latest
        if self.latest is not None and self._live_attempted:
            return self.latest
        live_provider = self.provider
        self.provider = self.demo
        self._placeholder_scan = True
        try:
            snapshot = await self.scan_once()
        finally:
            self._placeholder_scan = False
            self.provider = live_provider
        if self._live_attempted and self.latest is not None and self.latest is not snapshot:
            return self.latest
        if self.settings.use_live_market_data and self.latest is snapshot and not self._live_attempted:
            snapshot.data_status = DataStatus.DEMO
            snapshot.data_reason = WAITING_FOR_UPSTOX
            self.latest = snapshot
        return self.latest or snapshot

    async def scan_once(self) -> DashboardSnapshot:
        async with self._lock:
            if isinstance(self.provider, DemoMarketDataProvider):
                self.provider.advance()
            elif isinstance(self.provider, UpstoxMarketDataProvider):
                self.provider.fallback.advance()

            events = demo_events()
            strip_symbols = STRIP_SYMBOLS
            if isinstance(self.provider, UpstoxMarketDataProvider):
                await self.provider.prepare()
            quotes = await self.provider.get_quotes(strip_symbols + NIFTY_50)
            missing = [symbol for symbol in strip_symbols if symbol not in quotes]
            if missing:
                raise RuntimeError(f"Upstox quote missing for {', '.join(missing)}")
            constituents = [quotes[symbol] for symbol in NIFTY_50 if symbol in quotes]
            if not constituents:
                raise RuntimeError("Upstox returned no Nifty constituent quotes")
            nifty = quotes["NIFTY"]
            breadth = compute_breadth(constituents)

            async def sector_row(code: str, name: str) -> Optional[SectorSnapshot]:
                try:
                    q = await self.provider.get_quote(code)
                except Exception:
                    return None
                return SectorSnapshot(
                    symbol=code,
                    name=name,
                    ltp=q.ltp,
                    change_pct=q.change_pct,
                    momentum=q.change_pct,
                )

            sector_rows = await asyncio.gather(*(sector_row(code, name) for code, name in SECTOR_INDICES))
            sectors = rank_sectors([row for row in sector_rows if row is not None])

            try:
                nifty_chain = await self.provider.get_option_chain("NIFTY")
            except Exception:
                logger.warning("Nifty option chain unavailable; keeping stage 1 snapshot")
                nifty_chain = self.latest.nifty_options if self.latest is not None else self._empty_chain("NIFTY")
            try:
                sensex_chain = await self.provider.get_option_chain("SENSEX")
            except Exception:
                logger.warning("Sensex option chain unavailable; keeping stage 1 snapshot")
                sensex_chain = self.latest.sensex_options if self.latest is not None else self._empty_chain("SENSEX")

            try:
                nifty_15 = await self._candles("NIFTY", "15m", 90)
            except Exception:
                logger.warning("Nifty 15m candles unavailable")
                nifty_15 = []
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
                try:
                    prev = await self.provider.get_previous_day(symbol)
                except Exception:
                    quote_fallback = quotes.get(symbol)
                    if quote_fallback is None:
                        return
                    prev = {"high": quote_fallback.high, "low": quote_fallback.low, "close": quote_fallback.prev_close or quote_fallback.ltp}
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

            jobs = [
                evaluate("NIFTY", SignalCategory.NIFTY_OPTIONS, nifty_chain, "Nifty 50"),
                evaluate("SENSEX", SignalCategory.SENSEX_OPTIONS, sensex_chain, "Sensex"),
                evaluate("CRUDEOIL", SignalCategory.CRUDE_OIL, None, "MCX Crude Oil"),
            ]
            jobs.extend(evaluate(symbol, SignalCategory.INTRADAY_STOCKS, None, symbol) for symbol in scanned)
            gate = asyncio.Semaphore(4)

            async def guarded(job):
                async with gate:
                    await job

            await asyncio.gather(*(guarded(job) for job in jobs))

            signals.sort(key=lambda s: s.confluence_score, reverse=True)
            data_status, data_reason = self._resolve_data_status(strip_symbols)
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
                session_date=session_date_label(),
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
                    "upstox_configured": self.settings.upstox_configured,
                    "last_attempt_ist": self.last_attempt_ist(),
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

            if self._placeholder_scan and self._live_attempted and self.latest is not None:
                return self.latest
            self.latest = snapshot
            self._ready.set()
            self.scan_count += 1
            self.last_error = None
            self.last_attempt_at = snapshot.generated_at
            snapshot.scanner_meta["last_attempt_ist"] = self.last_attempt_ist()
            self._save_cached_snapshot(snapshot)
            logger.info("Scan %s complete: %s signals, regime=%s", self.scan_count, len(signals), regime.value)
            return snapshot

    def _resolve_data_status(self, strip_symbols: List[str]) -> tuple[DataStatus, str]:
        if not isinstance(self.provider, UpstoxMarketDataProvider):
            return DataStatus.DEMO, getattr(self.provider, "status_reason", "Demo simulation data")
        strip_real = all(symbol in self.provider.real_quotes for symbol in strip_symbols)
        if strip_real and not self.provider._circuit_open:
            if is_cash_market_open():
                return DataStatus.LIVE, "Live Upstox quotes"
            return DataStatus.EOD, f"EOD · {session_date_label()}"
        reason = self.provider.status_reason
        if not reason or reason == "Waiting for first Upstox quote" or WAITING_FOR_UPSTOX in reason:
            reason = "Upstox request failed"
        return DataStatus.DEMO, reason

    async def run_forever(self) -> None:
        self._running = True
        if self.settings.use_live_market_data:
            if self.latest is None:
                self.latest = self.loading_snapshot()
            try:
                await self.publish_fast_quotes()
            except Exception as exc:
                reason = self.provider.status_reason if isinstance(self.provider, UpstoxMarketDataProvider) else "Upstox request failed"
                if not str(reason).startswith("Upstox"):
                    reason = "Upstox request failed"
                self.note_attempt_failure(reason)
                logger.warning("Fast Upstox quote load failed: %s", type(exc).__name__)
        elif self.latest is None:
            try:
                await self.publish_demo_placeholder()
            except Exception:
                logger.exception("Demo placeholder scan failed")
        while self._running:
            await self._bounded_scan()
            closed = self.latest is not None and self.latest.data_status == DataStatus.EOD and self._has_real_prices()
            await asyncio.sleep(EOD_CACHE_SECONDS if closed else self.settings.scan_interval_seconds)

    def _schedule_quote_retry(self) -> None:
        if self._retry_task is not None and not self._retry_task.done():
            return

        async def _retry() -> None:
            await asyncio.sleep(5)
            if self._running or self.latest is None or not self._has_real_prices():
                self.kick_refresh()

        self._retry_task = asyncio.create_task(_retry())

    def stop(self) -> None:
        self._running = False


_ENGINE: Optional[ScanEngine] = None


def get_engine() -> ScanEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = ScanEngine(restore_cache=True)
    return _ENGINE
