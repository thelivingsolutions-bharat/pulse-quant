"""Realistic demo/simulation market data so the scanner works without API keys."""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone
from typing import Dict, List

import numpy as np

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
from app.universe import (
    DEMO_BASE_PRICES,
    DISPLAY_NAMES,
    NIFTY_50,
    SECTOR_INDICES,
    STOCK_BASE_PRICES,
)

IST = timezone(timedelta(hours=5, minutes=30))

TIMEFRAME_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1d": 375}

# Scenario drift keeps HTF trend and LTF triggers coherent in demo mode.
SCENARIO_DRIFT = {
    "NIFTY": 0.00018,
    "SENSEX": 0.00022,
    "BANKNIFTY": 0.00022,
    "INDIAVIX": -0.0004,
    "CRUDEOIL": 0.00036,
    "BANK": 0.00024,
    "IT": 0.00008,
    "FINSERVICE": 0.0002,
    "PHARMA": -0.00005,
    "AUTO": 0.00014,
    "METAL": 0.0001,
    "ENERGY": 0.00012,
    "FMCG": -0.00004,
    "REALTY": 0.00006,
    "INFRA": 0.00011,
    "MEDIA": -0.00008,
    "PSUBANK": 0.00018,
    "HDFCBANK": 0.00032,
    "ICICIBANK": 0.00028,
    "RELIANCE": 0.0002,
    "SBIN": 0.00026,
    "BHARTIARTL": 0.00018,
    "INFY": 0.00012,
    "TCS": 0.00006,
    "TATAMOTORS": 0.00022,
    "M&M": 0.00016,
    "SUNPHARMA": -0.00012,
    "HINDUNILVR": -0.0001,
    "ITC": -0.00006,
    "ASIANPAINT": -0.00014,
    "WIPRO": -0.00008,
}


def _base_price(symbol: str) -> float:
    if symbol in DEMO_BASE_PRICES:
        return DEMO_BASE_PRICES[symbol]
    return STOCK_BASE_PRICES.get(symbol, 1000.0)


def _seed_for(symbol: str, timeframe: str) -> int:
    digest = hashlib.md5(f"{symbol}:{timeframe}:pulse-quant".encode()).hexdigest()
    return int(digest[:8], 16)


class DemoMarketDataProvider(MarketDataProvider):
    status = "demo"
    status_reason = "Demo simulation data"

    def __init__(self) -> None:
        self._tick = 0
        self._pcr_anchor = {"NIFTY": 1.08, "SENSEX": 1.04}

    def advance(self) -> None:
        self._tick += 1

    def _now(self) -> datetime:
        return datetime.now(IST)

    def _session_progress(self) -> float:
        now = self._now()
        minutes = now.hour * 60 + now.minute
        # Keep a live-feeling session even outside cash hours.
        cash = max(0, min(375, minutes - (9 * 60 + 15)))
        return cash / 375.0

    def _generate_candles(self, symbol: str, timeframe: str, limit: int) -> List[Candle]:
        minutes = TIMEFRAME_MINUTES.get(timeframe, 5)
        rng = np.random.default_rng(_seed_for(symbol, timeframe) + self._tick // 8)
        fallback = 0.00012 if (_seed_for(symbol, "bias") % 2 == 0) else -0.0001
        drift = SCENARIO_DRIFT.get(symbol, fallback)
        vol = 0.0011 if symbol not in {"CRUDEOIL", "INDIAVIX"} else 0.0024
        if timeframe in {"1m", "3m"}:
            vol *= 0.7
        if timeframe in {"15m", "30m", "1d"}:
            vol *= 1.25
            drift *= 1.4

        price = _base_price(symbol) * (1 + drift * 40)
        now = self._now().replace(second=0, microsecond=0)
        candles: List[Candle] = []
        for i in range(limit):
            shock = rng.normal(drift, vol)
            # Inject a late-session impulse so LTF momentum / RVOL can fire.
            if i >= limit - 6:
                shock += abs(drift) * 3.1 + 0.00055 * (1 if drift >= 0 else -1)
            open_px = price
            close_px = max(0.05, price * (1 + shock))
            wick = abs(rng.normal(0, vol * 0.6))
            high = max(open_px, close_px) * (1 + wick)
            low = min(open_px, close_px) * (1 - wick)
            base_vol = 180000 if symbol in STOCK_BASE_PRICES else 1_200_000
            volume = float(base_vol * (0.7 + rng.random()) * (1.9 if i >= limit - 3 else 1.0))
            ts = now - timedelta(minutes=minutes * (limit - i))
            candles.append(
                Candle(ts=ts, open=round(open_px, 2), high=round(high, 2), low=round(low, 2), close=round(close_px, 2), volume=volume)
            )
            price = close_px
        return candles

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 120) -> List[Candle]:
        return self._generate_candles(symbol, timeframe, limit)

    async def get_previous_day(self, symbol: str) -> Dict[str, float]:
        # Anchor previous-day levels to the latest cash session on the 5m path.
        candles = self._generate_candles(symbol, "5m", 80)
        session = candles[-75:] if len(candles) >= 75 else candles
        session_open = session[0].open
        drift = SCENARIO_DRIFT.get(symbol, 0.0001)
        prev_close = session_open * (0.9965 if drift >= 0 else 1.0035)
        prev_high = max(session_open, prev_close) * 1.0045
        prev_low = min(session_open, prev_close) * 0.9955
        return {
            "high": round(prev_high, 2),
            "low": round(prev_low, 2),
            "close": round(prev_close, 2),
            "open": round(prev_close * 1.0008, 2),
        }

    def _quote_from_candles(self, symbol: str, candles: List[Candle], prev_close: float) -> Quote:
        last = candles[-1]
        day_open = candles[0].open
        high = max(c.high for c in candles)
        low = min(c.low for c in candles)
        change = last.close - prev_close
        change_pct = (change / prev_close) * 100 if prev_close else 0.0
        name = DISPLAY_NAMES.get(symbol, symbol)
        return Quote(
            symbol=symbol,
            name=name,
            ltp=last.close,
            open=day_open,
            high=high,
            low=low,
            close=last.close,
            prev_close=prev_close,
            change=round(change, 2),
            change_pct=round(change_pct, 2),
            volume=sum(c.volume for c in candles[-20:]),
            instrument_key=symbol,
        )

    async def get_quote(self, symbol: str) -> Quote:
        candles = await self.get_candles(symbol, "5m", 80)
        prev = await self.get_previous_day(symbol)
        return self._quote_from_candles(symbol, candles, prev["close"])

    async def get_quotes(self, symbols: List[str]) -> Dict[str, Quote]:
        out: Dict[str, Quote] = {}
        for symbol in symbols:
            out[symbol] = await self.get_quote(symbol)
        return out

    def _black_scholes_delta(self, spot: float, strike: float, iv: float, is_call: bool) -> float:
        # Fast ATM-aware approximation sufficient for strike selection.
        moneyness = (spot - strike) / max(spot, 1.0)
        base = 0.5 + moneyness * 4.5
        if not is_call:
            base = base - 1.0
        return float(max(-0.95, min(0.95, base if is_call else min(-0.05, base))))

    async def get_option_chain(self, underlying: str) -> OptionChainSnapshot:
        quote = await self.get_quote(underlying)
        spot = quote.ltp
        step = 50.0 if underlying == "NIFTY" else 100.0
        atm = round(spot / step) * step
        expiry_dt = self._now() + timedelta(days=(3 - self._now().weekday()) % 7 or 7)
        expiry = expiry_dt.strftime("%Y-%m-%d")
        vix_quote = await self.get_quote("INDIAVIX")
        india_vix = max(10.0, vix_quote.ltp)
        rng = np.random.default_rng(_seed_for(underlying, "chain") + self._tick // 5)
        strikes: List[OptionStrike] = []
        for i in range(-8, 9):
            strike = atm + i * step
            dist = abs(strike - spot) / step
            call_oi = float(180000 * math.exp(-0.18 * max(0, strike - spot) / step) + 90000 * math.exp(-0.35 * dist) + rng.integers(2000, 12000))
            put_oi = float(190000 * math.exp(-0.18 * max(0, spot - strike) / step) + 90000 * math.exp(-0.35 * dist) + rng.integers(2000, 12000))
            # Build a put wall just below spot and a call wall just above.
            if strike == atm - step:
                put_oi *= 1.55
            if strike == atm + 2 * step:
                call_oi *= 1.6
            call_oi_chg = float(rng.normal(8000 if quote.change > 0 else -4000, 6000))
            put_oi_chg = float(rng.normal(7000 if quote.change > 0 else 2000, 6000))
            iv = 11.5 + dist * 0.35 + (0.4 if strike < spot else 0.0) + rng.normal(0, 0.15)
            time_value = (92.0 if underlying == "NIFTY" else 118.0) * math.exp(-0.16 * dist)
            call_ltp = max(2.5, max(spot - strike, 0.0) + time_value + rng.normal(0, 1.1))
            put_ltp = max(2.5, max(strike - spot, 0.0) + time_value * 0.96 + rng.normal(0, 1.1))
            gamma = 0.0018 * math.exp(-0.2 * dist)
            theta = -6.5 - dist * 0.3
            strikes.append(
                OptionStrike(
                    strike=strike,
                    expiry=expiry,
                    call_ltp=round(float(call_ltp), 2),
                    put_ltp=round(float(put_ltp), 2),
                    call_oi=round(call_oi, 0),
                    put_oi=round(put_oi, 0),
                    call_oi_change=round(call_oi_chg, 0),
                    put_oi_change=round(put_oi_chg, 0),
                    call_volume=float(rng.integers(8000, 90000)),
                    put_volume=float(rng.integers(8000, 90000)),
                    call_iv=round(float(iv), 2),
                    put_iv=round(float(iv + 0.35), 2),
                    call_delta=round(self._black_scholes_delta(spot, strike, iv, True), 3),
                    put_delta=round(self._black_scholes_delta(spot, strike, iv, False), 3),
                    call_gamma=round(gamma, 5),
                    put_gamma=round(gamma, 5),
                    call_theta=round(theta, 2),
                    put_theta=round(theta * 0.92, 2),
                )
            )
        strikes = annotate_buildup(strikes, quote.change)
        pcr = put_call_ratio(strikes)
        walls = oi_walls(strikes, spot)
        atm_row = atm_strike(spot, strikes)
        snapshot = OptionChainSnapshot(
            underlying=underlying,
            spot=spot,
            expiry=expiry,
            pcr=round(pcr, 3),
            pcr_shift=round(pcr - self._pcr_anchor.get(underlying, 1.0), 3),
            max_pain=max_pain(strikes),
            atm_iv=round(((atm_row.call_iv + atm_row.put_iv) / 2.0) if atm_row else 12.0, 2),
            iv_skew=round(iv_skew(strikes, spot), 3),
            call_wall=walls["call_wall"],
            put_wall=walls["put_wall"],
            india_vix=round(india_vix, 2),
            vix_regime=vix_regime(india_vix),
            strikes=strikes,
        )
        snapshot.summary = summarize_chain(snapshot)
        return snapshot

    def universe_symbols(self) -> List[str]:
        sectors = [code for code, _ in SECTOR_INDICES]
        return ["NIFTY", "SENSEX", "BANKNIFTY", "INDIAVIX", "CRUDEOIL", *sectors, *NIFTY_50]
