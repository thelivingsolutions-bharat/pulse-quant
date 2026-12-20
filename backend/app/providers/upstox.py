"""Modular Upstox API v2/v3 client with token, rate-limit, and demo fallback."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx

from app.market_hours import is_cash_market_open, last_completed_session_date

from app.config import Settings
from app.engine.options import (
    annotate_buildup,
    atm_strike,
    iv_skew,
    max_pain,
    oi_walls,
    put_call_ratio,
    summarize_chain,
    vix_regime,
)
from app.models import Candle, OptionChainSnapshot, OptionStrike, Quote
from app.providers.base import MarketDataProvider
from app.providers.demo import DemoMarketDataProvider
from app.universe import DISPLAY_NAMES, INDEX_INSTRUMENTS, NIFTY_50

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))

UPSTOX_INTERVAL = {
    "1m": "1minute",
    "3m": "3minute",
    "5m": "5minute",
    "15m": "15minute",
    "30m": "30minute",
    "1d": "day",
}


class RateLimiter:
    def __init__(self, max_calls: int = 8, period: float = 1.0) -> None:
        self.max_calls = max_calls
        self.period = period
        self._hits: List[float] = []
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            self._hits = [t for t in self._hits if now - t < self.period]
            if len(self._hits) >= self.max_calls:
                sleep_for = self.period - (now - self._hits[0]) + 0.01
                await asyncio.sleep(max(sleep_for, 0.01))
            self._hits.append(time.monotonic())


def safe_upstox_reason(exc: Exception | None = None, status_code: int | None = None) -> str:
    if status_code in {401, 403}:
        return "Upstox rejected the API key"
    if status_code == 429:
        return "Upstox rate limited the request"
    if isinstance(exc, httpx.TimeoutException):
        return "Upstox request timed out"
    if isinstance(exc, PermissionError):
        return "Upstox rejected the API key"
    return "Upstox request failed; using demo data"


class UpstoxMarketDataProvider(MarketDataProvider):
    status = "demo"
    status_reason = "Waiting for first Upstox quote"

    def __init__(self, settings: Settings, fallback: Optional[DemoMarketDataProvider] = None) -> None:
        self.settings = settings
        self.fallback = fallback or DemoMarketDataProvider()
        self.limiter = RateLimiter()
        credential = settings.upstox_credential
        self._client = httpx.AsyncClient(
            base_url=settings.upstox_base_url.rstrip("/"),
            timeout=httpx.Timeout(6.0, connect=3.0),
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {credential}",
                "Api-Version": "2.0",
            },
        )
        self._instrument_cache: Dict[str, str] = dict(INDEX_INSTRUMENTS)

    def mark_live(self) -> None:
        if is_cash_market_open():
            self.status = "live"
            self.status_reason = "Live Upstox quotes"
        else:
            self.status = "eod"
            self.status_reason = "Live (EOD / Market Closed)"

    def mark_fallback(self, reason: str) -> None:
        self.status = "demo"
        self.status_reason = reason

    async def close(self) -> None:
        await self._client.aclose()

    def instrument_key(self, symbol: str) -> str:
        if symbol in self._instrument_cache:
            return self._instrument_cache[symbol]
        if symbol in NIFTY_50:
            key = f"NSE_EQ|{symbol}"
            self._instrument_cache[symbol] = key
            return key
        return symbol

    async def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        await self.limiter.acquire()
        try:
            response = await self._client.get(path, params=params)
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", "1.5"))
                logger.warning("Upstox rate limited, sleeping %.2fs", retry_after)
                await asyncio.sleep(retry_after)
                await self.limiter.acquire()
                response = await self._client.get(path, params=params)
            if response.status_code in {401, 403}:
                reason = safe_upstox_reason(status_code=response.status_code)
                logger.error("Upstox auth failed (%s). Falling back to demo data.", response.status_code)
                self.mark_fallback(reason)
                raise PermissionError(reason)
            if response.status_code == 429:
                self.mark_fallback(safe_upstox_reason(status_code=429))
            response.raise_for_status()
            payload = response.json()
            self.mark_live()
            return payload.get("data", payload)
        except Exception as exc:
            reason = safe_upstox_reason(exc, getattr(getattr(exc, "response", None), "status_code", None))
            self.mark_fallback(reason)
            logger.warning("Upstox request failed for %s: %s", path, reason)
            raise

    def _encode_key(self, symbol: str) -> str:
        return quote(self.instrument_key(symbol), safe="")

    def _quote_from_candle(self, symbol: str, candle: Candle, prev_close: float) -> Quote:
        change = candle.close - prev_close
        return Quote(
            symbol=symbol,
            name=DISPLAY_NAMES.get(symbol, symbol),
            ltp=candle.close,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            prev_close=prev_close,
            change=round(change, 2),
            change_pct=round((change / prev_close) * 100, 2) if prev_close else 0.0,
            volume=candle.volume,
            instrument_key=self.instrument_key(symbol),
        )

    async def _eod_quote(self, symbol: str) -> Quote:
        daily = await self.get_candles(symbol, "1d", 5)
        if self.status == "demo" or not daily:
            raise ValueError(self.status_reason or "no historical candles")
        session = daily[-1]
        prev_close = daily[-2].close if len(daily) >= 2 else session.open
        self.mark_live()
        return self._quote_from_candle(symbol, session, prev_close)

    async def get_quote(self, symbol: str) -> Quote:
        if not is_cash_market_open():
            try:
                return await self._eod_quote(symbol)
            except Exception as exc:
                if self.status not in {"demo", "eod"} or self.status_reason == "Waiting for first Upstox quote":
                    self.mark_fallback(safe_upstox_reason(exc))
                return await self.fallback.get_quote(symbol)
        try:
            key = self.instrument_key(symbol)
            data = await self._get("/v2/market-quote/quotes", params={"instrument_key": key})
            row = next(iter(data.values())) if isinstance(data, dict) else data
            ohlc = row.get("ohlc", {})
            ltp = float(row.get("last_price") or row.get("ltp") or 0)
            prev = float(ohlc.get("close") or row.get("close") or ltp)
            change = ltp - prev
            return Quote(
                symbol=symbol,
                name=DISPLAY_NAMES.get(symbol, symbol),
                ltp=ltp,
                open=float(ohlc.get("open") or ltp),
                high=float(ohlc.get("high") or ltp),
                low=float(ohlc.get("low") or ltp),
                close=ltp,
                prev_close=prev,
                change=round(change, 2),
                change_pct=round((change / prev) * 100, 2) if prev else 0.0,
                volume=float(row.get("volume") or 0),
                instrument_key=key,
            )
        except Exception as exc:
            if self.status != "demo" or self.status_reason == "Waiting for first Upstox quote":
                self.mark_fallback(safe_upstox_reason(exc))
            return await self.fallback.get_quote(symbol)

    async def get_quotes(self, symbols: List[str]) -> Dict[str, Quote]:
        semaphore = asyncio.Semaphore(6)

        async def one(symbol: str) -> tuple[str, Quote]:
            async with semaphore:
                return symbol, await self.get_quote(symbol)

        pairs = await asyncio.gather(*(one(symbol) for symbol in symbols))
        return dict(pairs)

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 120) -> List[Candle]:
        try:
            key = self._encode_key(symbol)
            interval = UPSTOX_INTERVAL.get(timeframe, "5minute")
            to_date = datetime.now(IST).date() if is_cash_market_open() else last_completed_session_date()
            from_date = to_date - timedelta(days=10 if timeframe != "1d" else 40)
            path = f"/v2/historical-candle/{key}/{interval}/{to_date.isoformat()}/{from_date.isoformat()}"
            try:
                data = await self._get(path)
            except Exception:
                if timeframe == "15m":
                    data = await self._get(
                        f"/v3/historical-candle/{key}/minutes/15/{to_date.isoformat()}/{from_date.isoformat()}"
                    )
                elif timeframe == "1d":
                    data = await self._get(
                        f"/v3/historical-candle/{key}/days/1/{to_date.isoformat()}/{from_date.isoformat()}"
                    )
                else:
                    raise
            rows = data.get("candles", [])
            candles: List[Candle] = []
            for row in rows:
                candles.append(
                    Candle(
                        ts=datetime.fromisoformat(row[0]),
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                        volume=float(row[5] if len(row) > 5 else 0),
                    )
                )
            candles.sort(key=lambda c: c.ts)
            if len(candles) < 20 and is_cash_market_open():
                intra = await self._get(f"/v2/historical-candle/intraday/{key}/{interval}")
                for row in intra.get("candles", []):
                    candles.append(
                        Candle(
                            ts=datetime.fromisoformat(row[0]),
                            open=float(row[1]),
                            high=float(row[2]),
                            low=float(row[3]),
                            close=float(row[4]),
                            volume=float(row[5] if len(row) > 5 else 0),
                        )
                    )
                candles.sort(key=lambda c: c.ts)
            return candles[-limit:]
        except Exception as exc:
            if self.status != "demo" or self.status_reason == "Waiting for first Upstox quote":
                self.mark_fallback(safe_upstox_reason(exc))
            return await self.fallback.get_candles(symbol, timeframe, limit)

    async def get_previous_day(self, symbol: str) -> Dict[str, float]:
        candles = await self.get_candles(symbol, "1d", 5)
        if not candles:
            return await self.fallback.get_previous_day(symbol)
        # After the close or on a weekend, the latest daily bar is the last completed session.
        if is_cash_market_open() and len(candles) >= 2:
            prev = candles[-2]
        else:
            prev = candles[-1]
        return {"high": prev.high, "low": prev.low, "close": prev.close, "open": prev.open}

    async def get_option_chain(self, underlying: str) -> OptionChainSnapshot:
        try:
            key = self.instrument_key(underlying)
            quote = await self.get_quote(underlying)
            expiry_data = await self._get("/v2/option/contract", params={"instrument_key": key})
            expiries = []
            if isinstance(expiry_data, list):
                expiries = sorted({row.get("expiry") for row in expiry_data if row.get("expiry")})
            expiry = expiries[0] if expiries else (datetime.now(IST) + timedelta(days=3)).strftime("%Y-%m-%d")
            chain = await self._get("/v2/option/chain", params={"instrument_key": key, "expiry_date": expiry})
            rows = chain if isinstance(chain, list) else chain.get("data", [])
            strikes: List[OptionStrike] = []
            for row in rows:
                call = row.get("call_options", {}) or {}
                put = row.get("put_options", {}) or {}
                call_md = call.get("market_data", {}) or {}
                put_md = put.get("market_data", {}) or {}
                call_gk = call.get("option_greeks", {}) or {}
                put_gk = put.get("option_greeks", {}) or {}
                strikes.append(
                    OptionStrike(
                        strike=float(row.get("strike_price") or 0),
                        expiry=str(expiry),
                        call_ltp=float(call_md.get("ltp") or 0),
                        put_ltp=float(put_md.get("ltp") or 0),
                        call_oi=float(call_md.get("oi") or 0),
                        put_oi=float(put_md.get("oi") or 0),
                        call_oi_change=float(call_md.get("oi") or 0) - float(call_md.get("prev_oi") or 0),
                        put_oi_change=float(put_md.get("oi") or 0) - float(put_md.get("prev_oi") or 0),
                        call_volume=float(call_md.get("volume") or 0),
                        put_volume=float(put_md.get("volume") or 0),
                        call_iv=float(call_gk.get("iv") or 0),
                        put_iv=float(put_gk.get("iv") or 0),
                        call_delta=float(call_gk.get("delta") or 0),
                        put_delta=float(put_gk.get("delta") or 0),
                        call_gamma=float(call_gk.get("gamma") or 0),
                        put_gamma=float(put_gk.get("gamma") or 0),
                        call_theta=float(call_gk.get("theta") or 0),
                        put_theta=float(put_gk.get("theta") or 0),
                    )
                )
            if not strikes:
                raise ValueError("empty option chain")
            strikes = annotate_buildup(strikes, quote.change)
            vix = await self.get_quote("INDIAVIX")
            walls = oi_walls(strikes, quote.ltp)
            atm = atm_strike(quote.ltp, strikes)
            snapshot = OptionChainSnapshot(
                underlying=underlying,
                spot=quote.ltp,
                expiry=str(expiry),
                pcr=round(put_call_ratio(strikes), 3),
                max_pain=max_pain(strikes),
                atm_iv=round(((atm.call_iv + atm.put_iv) / 2.0) if atm else 0.0, 2),
                iv_skew=round(iv_skew(strikes, quote.ltp), 3),
                call_wall=walls["call_wall"],
                put_wall=walls["put_wall"],
                india_vix=vix.ltp,
                vix_regime=vix_regime(vix.ltp),
                strikes=strikes,
            )
            snapshot.summary = summarize_chain(snapshot)
            return snapshot
        except Exception as exc:
            if self.status != "demo" or self.status_reason == "Waiting for first Upstox quote":
                self.mark_fallback(safe_upstox_reason(exc))
            return await self.fallback.get_option_chain(underlying)
