"""Modular Upstox API v2/v3 client with token, rate-limit, and demo fallback."""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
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
from app.universe import DISPLAY_NAMES, INDEX_INSTRUMENTS, NIFTY_50, SYMBOL_ALIASES

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))

V3_CANDLE = {
    "1m": ("minutes", "1"),
    "3m": ("minutes", "3"),
    "5m": ("minutes", "5"),
    "15m": ("minutes", "15"),
    "30m": ("minutes", "30"),
    "1d": ("days", "1"),
}
V2_CANDLE = {
    "1m": "1minute",
    "30m": "30minute",
    "1d": "day",
}
INSTRUMENT_MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
WAITING_REASON = "Waiting for first Upstox quote"


def normalize_candles(candles: List[Candle]) -> List[Candle]:
    """Sort ascending and keep the last print for each timestamp."""
    by_ts: Dict[datetime, Candle] = {}
    for candle in candles:
        by_ts[candle.ts] = candle
    return [by_ts[ts] for ts in sorted(by_ts)]


def candles_through_session(candles: List[Candle], session_date) -> List[Candle]:
    kept = []
    for candle in normalize_candles(candles):
        stamp = candle.ts.astimezone(IST) if candle.ts.tzinfo else candle.ts.replace(tzinfo=IST)
        if stamp.date() <= session_date:
            kept.append(candle)
    return kept


class RateLimiter:
    def __init__(self, max_calls: int = 10, period: float = 1.0) -> None:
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


def _sanitize_message(message: str, secret: str = "") -> str:
    cleaned = " ".join(str(message).split())
    if secret and secret in cleaned:
        cleaned = cleaned.replace(secret, "[redacted]")
    cleaned = cleaned.replace("Bearer ", "")
    return cleaned[:180]


def reason_from_response(response: httpx.Response, secret: str = "") -> str:
    status = response.status_code
    code = ""
    message = ""
    try:
        payload = response.json()
        errors = payload.get("errors") if isinstance(payload, dict) else None
        if isinstance(errors, list) and errors:
            first = errors[0] if isinstance(errors[0], dict) else {}
            code = str(first.get("errorCode") or first.get("error_code") or "")
            message = str(first.get("message") or "")
        elif isinstance(payload, dict):
            message = str(payload.get("message") or payload.get("error") or "")
    except Exception:
        message = ""
    message = _sanitize_message(message, secret)
    if status in {401, 403} and not message:
        message = "Invalid token"
    if code and message:
        return f"Upstox HTTP {status} ({code}): {message}"
    if message:
        return f"Upstox HTTP {status}: {message}"
    if status:
        return f"Upstox HTTP {status}"
    return "Upstox request failed"


def safe_upstox_reason(
    exc: Exception | None = None,
    status_code: int | None = None,
    response: httpx.Response | None = None,
    secret: str = "",
) -> str:
    if response is not None:
        return reason_from_response(response, secret)
    if isinstance(exc, httpx.TimeoutException):
        return "Upstox timeout"
    if isinstance(exc, httpx.ConnectError):
        return "Upstox connection failed"
    if status_code:
        if status_code in {401, 403}:
            return f"Upstox HTTP {status_code}: Invalid token"
        return f"Upstox HTTP {status_code}"
    if isinstance(exc, PermissionError):
        text = _sanitize_message(str(exc), secret)
        if text.startswith("Upstox HTTP"):
            return text
        return "Upstox HTTP 401: Invalid token"
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        return reason_from_response(exc.response, secret)
    return "Upstox request failed"


class UpstoxMarketDataProvider(MarketDataProvider):
    status = "demo"
    status_reason = WAITING_REASON

    def __init__(self, settings: Settings, fallback: Optional[DemoMarketDataProvider] = None) -> None:
        self.settings = settings
        self.fallback = fallback or DemoMarketDataProvider()
        self.limiter = RateLimiter()
        self._secret = settings.upstox_credential
        self._client = httpx.AsyncClient(
            base_url=settings.upstox_base_url.rstrip("/"),
            timeout=httpx.Timeout(15.0, connect=12.0),
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {self._secret}",
                "Api-Version": "2.0",
            },
        )
        self._instrument_cache: Dict[str, str] = dict(INDEX_INSTRUMENTS)
        self._candle_cache: Dict[Tuple[str, str, str], Tuple[float, List[Candle]]] = {}
        self._candle_ok: Dict[Tuple[str, str], bool] = {}
        self.real_quotes: set[str] = set()
        self._auth_ok = False
        self._circuit_open = False
        self._prepared = False
        self._prepare_lock = asyncio.Lock()
        self._candle_sem = asyncio.Semaphore(6)

    def mark_live(self) -> None:
        if self._circuit_open:
            return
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

    async def prepare(self) -> None:
        async with self._prepare_lock:
            if self._prepared:
                return
            await self._load_instruments()
            await self._probe_auth()
            self._prepared = True

    async def _load_instruments(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=12.0)) as client:
                response = await client.get(INSTRUMENT_MASTER_URL)
                response.raise_for_status()
            rows = json.loads(gzip.decompress(response.content))
        except Exception as exc:
            logger.warning("Upstox instrument master unavailable: %s", type(exc).__name__)
            return

        equity: Dict[str, str] = {}
        crude: List[Tuple[datetime, str]] = []
        today = datetime.now(IST).date()
        for row in rows:
            if not isinstance(row, dict):
                continue
            segment = row.get("segment")
            key = row.get("instrument_key")
            symbol = row.get("trading_symbol")
            if segment == "NSE_EQ" and symbol and key:
                equity[str(symbol)] = str(key)
            if (
                segment == "MCX_FO"
                and row.get("instrument_type") == "FUT"
                and str(symbol or "").startswith("CRUDEOIL FUT")
                and key
                and row.get("expiry")
            ):
                expiry = datetime.fromtimestamp(float(row["expiry"]) / 1000, IST)
                if expiry.date() >= today:
                    crude.append((expiry, str(key)))
        for symbol in NIFTY_50:
            lookup = SYMBOL_ALIASES.get(symbol, symbol)
            if lookup in equity:
                self._instrument_cache[symbol] = equity[lookup]
            elif symbol in equity:
                self._instrument_cache[symbol] = equity[symbol]
        if crude:
            crude.sort(key=lambda item: item[0])
            self._instrument_cache["CRUDEOIL"] = crude[0][1]
        else:
            self._instrument_cache.pop("CRUDEOIL", None)

    async def _probe_auth(self) -> None:
        try:
            await self.limiter.acquire()
            response = await self._client.get(
                "/v2/market-quote/ltp",
                params={"instrument_key": "NSE_INDEX|Nifty 50"},
            )
        except Exception as exc:
            self._auth_ok = False
            self._circuit_open = True
            self.mark_fallback(safe_upstox_reason(exc, secret=self._secret))
            return
        if response.status_code >= 400:
            self._auth_ok = False
            self._circuit_open = True
            self.mark_fallback(reason_from_response(response, self._secret))
            return
        self._auth_ok = True
        self._circuit_open = False
        self.mark_live()

    def instrument_key(self, symbol: str) -> str:
        if symbol in self._instrument_cache:
            return self._instrument_cache[symbol]
        if symbol in NIFTY_50:
            return f"NSE_EQ|{SYMBOL_ALIASES.get(symbol, symbol)}"
        return symbol

    async def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if self._circuit_open:
            raise PermissionError(self.status_reason)
        await self.limiter.acquire()
        try:
            response = await self._client.get(path, params=params)
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", "1.5"))
                logger.warning("Upstox rate limited, sleeping %.2fs", min(retry_after, 2.0))
                await asyncio.sleep(min(retry_after, 2.0))
                await self.limiter.acquire()
                response = await self._client.get(path, params=params)
            if response.status_code >= 400:
                reason = reason_from_response(response, self._secret)
                if response.status_code in {401, 403}:
                    self._circuit_open = True
                    self._auth_ok = False
                self.mark_fallback(reason)
                logger.warning("Upstox request failed for %s: %s", path, reason)
                raise PermissionError(reason)
            payload = response.json()
            self.mark_live()
            return payload.get("data", payload)
        except PermissionError:
            raise
        except httpx.TimeoutException:
            logger.warning("Upstox timeout for %s, retrying once", path)
            try:
                await self.limiter.acquire()
                response = await self._client.get(path, params=params)
                if response.status_code >= 400:
                    reason = reason_from_response(response, self._secret)
                    self.mark_fallback(reason)
                    raise PermissionError(reason)
                payload = response.json()
                self.mark_live()
                return payload.get("data", payload)
            except PermissionError:
                raise
            except Exception as retry_exc:
                reason = "Upstox quotes timeout" if "market-quote" in path else "Upstox candle timeout" if "historical-candle" in path else "Upstox timeout"
                self.mark_fallback(reason)
                logger.warning("Upstox retry failed for %s: %s", path, type(retry_exc).__name__)
                raise
        except Exception as exc:
            response = getattr(exc, "response", None)
            reason = safe_upstox_reason(
                exc,
                getattr(response, "status_code", None),
                response if isinstance(response, httpx.Response) else None,
                self._secret,
            )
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
        if not daily or not self._candle_ok.get((symbol, "1d")):
            raise ValueError(self.status_reason or "no historical candles")
        session = daily[-1]
        prev_close = daily[-2].close if len(daily) >= 2 else session.open
        return self._quote_from_candle(symbol, session, prev_close)

    def _quote_row(self, data: Any, key: str) -> Dict[str, Any]:
        if not isinstance(data, dict) or not data:
            raise ValueError("empty quote")
        if "last_price" in data or "ltp" in data:
            return data
        wanted = key.replace("|", ":")
        for candidate, row in data.items():
            if not isinstance(row, dict):
                continue
            token = str(row.get("instrument_token") or candidate)
            if candidate in {key, wanted} or token in {key, wanted}:
                return row
        row = next(iter(data.values()))
        if not isinstance(row, dict):
            raise ValueError("empty quote")
        return row

    async def _market_quote(self, symbol: str) -> Quote:
        key = self.instrument_key(symbol)
        data = await self._get("/v2/market-quote/quotes", params={"instrument_key": key})
        row = self._quote_row(data, key)
        ohlc = row.get("ohlc") or {}
        ltp = float(row.get("last_price") or row.get("ltp") or 0)
        if ltp <= 0:
            raise ValueError("quote returned no price")
        prev = float(ohlc.get("close") or row.get("close") or 0)
        if row.get("net_change") is not None:
            change = float(row.get("net_change") or 0)
        else:
            change = ltp - prev if prev else 0.0
        if prev <= 0:
            prev = ltp - change if change else ltp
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

    async def _session_trade_quote(self, symbol: str) -> Quote:
        """Last traded price from the completed session, not the daily settlement close."""
        daily = await self.get_candles(symbol, "1d", 5)
        if not daily or not self._candle_ok.get((symbol, "1d")):
            raise ValueError(self.status_reason or "no historical candles")
        session = daily[-1]
        prev_close = daily[-2].close if len(daily) >= 2 else session.open
        intraday = await self.get_candles(symbol, "1m", 8)
        trade = intraday[-1] if intraday and self._candle_ok.get((symbol, "1m")) else session
        quote = self._quote_from_candle(symbol, trade, prev_close)
        quote.open = session.open
        quote.high = session.high
        quote.low = session.low
        return quote

    def _quote_from_row(self, symbol: str, key: str, row: Dict[str, Any]) -> Quote:
        ohlc = row.get("ohlc") or {}
        ltp = float(row.get("last_price") or row.get("ltp") or 0)
        if ltp <= 0:
            raise ValueError("quote returned no price")
        prev = float(ohlc.get("close") or row.get("close") or 0)
        if row.get("net_change") is not None:
            change = float(row.get("net_change") or 0)
        else:
            change = ltp - prev if prev else 0.0
        if prev <= 0:
            prev = ltp - change if change else ltp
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

    async def get_quote(self, symbol: str) -> Quote:
        if self._circuit_open:
            self.real_quotes.discard(symbol)
            raise PermissionError(self.status_reason)
        try:
            quote_row = await self._market_quote(symbol)
            self.real_quotes.add(symbol)
            self.mark_live()
            return quote_row
        except Exception as quote_exc:
            if isinstance(quote_exc, PermissionError):
                self._circuit_open = True
            if self._circuit_open:
                self.real_quotes.discard(symbol)
                if not str(self.status_reason).startswith("Upstox"):
                    self.mark_fallback(safe_upstox_reason(quote_exc, secret=self._secret))
                raise
            try:
                quote_row = await self._session_trade_quote(symbol)
                self.real_quotes.add(symbol)
                self.mark_live()
                return quote_row
            except Exception as exc:
                self.real_quotes.discard(symbol)
                if not str(self.status_reason).startswith("Upstox"):
                    self.mark_fallback(safe_upstox_reason(exc or quote_exc, secret=self._secret))
                # Live mode must not paint a demo LTP over a failed Upstox read.
                raise

    async def get_quotes(self, symbols: List[str]) -> Dict[str, Quote]:
        if not self._prepared:
            await self.prepare()
        if self._circuit_open:
            raise PermissionError(self.status_reason)
        quotes: Dict[str, Quote] = {}
        keyed = [(symbol, self.instrument_key(symbol)) for symbol in symbols]
        for start in range(0, len(keyed), 40):
            chunk = keyed[start:start + 40]
            data = await self._get(
                "/v2/market-quote/quotes",
                params={"instrument_key": ",".join(key for _, key in chunk)},
            )
            for symbol, key in chunk:
                try:
                    row = self._quote_row(data, key)
                    quotes[symbol] = self._quote_from_row(symbol, key, row)
                    self.real_quotes.add(symbol)
                except Exception:
                    logger.warning("Batched Upstox quote missing for %s", symbol)
        if quotes:
            self.mark_live()
        return quotes

    def _parse_candles(self, rows: List[Any]) -> List[Candle]:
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
        return normalize_candles(candles)

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 120) -> List[Candle]:
        if self._circuit_open:
            self._candle_ok[(symbol, timeframe)] = False
            return await self.fallback.get_candles(symbol, timeframe, limit)
        to_date = datetime.now(IST).date() if is_cash_market_open() else last_completed_session_date()
        cache_key = (symbol, timeframe, to_date.isoformat())
        cached = self._candle_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 90:
            self._candle_ok[(symbol, timeframe)] = True
            return cached[1][-limit:]
        async with self._candle_sem:
            cached = self._candle_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < 90:
                self._candle_ok[(symbol, timeframe)] = True
                return cached[1][-limit:]
            try:
                key = self._encode_key(symbol)
                unit, interval = V3_CANDLE.get(timeframe, ("minutes", "5"))
                from_date = to_date - timedelta(days=10 if timeframe != "1d" else 40)
                path = f"/v3/historical-candle/{key}/{unit}/{interval}/{to_date.isoformat()}/{from_date.isoformat()}"
                try:
                    data = await self._get(path)
                except Exception:
                    v2_interval = V2_CANDLE.get(timeframe)
                    if not v2_interval or self._circuit_open:
                        raise
                    data = await self._get(
                        f"/v2/historical-candle/{key}/{v2_interval}/{to_date.isoformat()}/{from_date.isoformat()}"
                    )
                rows = data.get("candles", []) if isinstance(data, dict) else []
                candles = candles_through_session(self._parse_candles(rows), to_date)
                if len(candles) < 20 and is_cash_market_open() and timeframe in V2_CANDLE:
                    intra = await self._get(f"/v2/historical-candle/intraday/{key}/{V2_CANDLE[timeframe]}")
                    candles.extend(self._parse_candles(intra.get("candles", []) if isinstance(intra, dict) else []))
                    candles = candles_through_session(candles, to_date)
                if not candles:
                    raise ValueError("empty historical candles")
                if timeframe == "1d" and candles[-1].ts.astimezone(IST).date() < to_date:
                    logger.warning("Upstox daily candle for %s is older than %s", symbol, to_date.isoformat())
                self._candle_ok[(symbol, timeframe)] = True
                self._candle_cache[cache_key] = (time.monotonic(), candles)
                self.mark_live()
                return candles[-limit:]
            except Exception as exc:
                self._candle_ok[(symbol, timeframe)] = False
                if not str(self.status_reason).startswith("Upstox"):
                    self.mark_fallback(safe_upstox_reason(exc, secret=self._secret))
                if self._circuit_open:
                    return await self.fallback.get_candles(symbol, timeframe, limit)
                raise

    async def get_previous_day(self, symbol: str) -> Dict[str, float]:
        candles = await self.get_candles(symbol, "1d", 5)
        if not candles or not self._candle_ok.get((symbol, "1d")):
            if self._circuit_open:
                return await self.fallback.get_previous_day(symbol)
            raise ValueError(self.status_reason or "no historical candles")
        if is_cash_market_open() and len(candles) >= 2:
            prev = candles[-2]
        else:
            prev = candles[-1]
        return {"high": prev.high, "low": prev.low, "close": prev.close, "open": prev.open}

    async def get_option_chain(self, underlying: str) -> OptionChainSnapshot:
        if self._circuit_open:
            return await self.fallback.get_option_chain(underlying)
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
            if not str(self.status_reason).startswith("Upstox"):
                self.mark_fallback(safe_upstox_reason(exc, secret=self._secret))
            if self._circuit_open:
                return await self.fallback.get_option_chain(underlying)
            raise
