"""Institutional reference levels: CPR, PDH/PDL/PDC, ORB, VWAP."""

from __future__ import annotations

from typing import Dict, Sequence

import numpy as np

from app.engine.indicators import vwap_bands
from app.models import Candle


def central_pivot_range(prev_high: float, prev_low: float, prev_close: float) -> Dict[str, float]:
    pivot = (prev_high + prev_low + prev_close) / 3.0
    bc = (prev_high + prev_low) / 2.0
    tc = (pivot - bc) + pivot
    r1 = 2 * pivot - prev_low
    s1 = 2 * pivot - prev_high
    r2 = pivot + (prev_high - prev_low)
    s2 = pivot - (prev_high - prev_low)
    width = abs(tc - bc)
    return {
        "pivot": pivot,
        "tc": max(tc, bc),
        "bc": min(tc, bc),
        "r1": r1,
        "s1": s1,
        "r2": r2,
        "s2": s2,
        "width": width,
        "narrow": width / pivot < 0.0025 if pivot else False,
    }


def previous_day_levels(prev_high: float, prev_low: float, prev_close: float) -> Dict[str, float]:
    return {"pdh": prev_high, "pdl": prev_low, "pdc": prev_close}


def opening_range(candles: Sequence[Candle], bars: int = 3) -> Dict[str, float]:
    window = list(candles[: max(1, min(bars, len(candles)))])
    high = max(c.high for c in window)
    low = min(c.low for c in window)
    return {"orb_high": high, "orb_low": low, "orb_mid": (high + low) / 2.0}


def session_vwap_levels(candles: Sequence[Candle]) -> Dict[str, float]:
    if not candles:
        return {"vwap": 0.0, "vwap_upper": 0.0, "vwap_lower": 0.0}
    high = np.array([c.high for c in candles], dtype=float)
    low = np.array([c.low for c in candles], dtype=float)
    close = np.array([c.close for c in candles], dtype=float)
    volume = np.array([max(c.volume, 1.0) for c in candles], dtype=float)
    bands = vwap_bands(high, low, close, volume, num_std=1.0)
    return {
        "vwap": float(bands["vwap"][-1]),
        "vwap_upper": float(bands["upper"][-1]),
        "vwap_lower": float(bands["lower"][-1]),
    }


def classify_level_context(price: float, levels: Dict[str, float]) -> Dict[str, str]:
    notes = {}
    if price > levels.get("pdh", price + 1):
        notes["pdh"] = "above PDH"
    elif price < levels.get("pdl", price - 1):
        notes["pdl"] = "below PDL"
    else:
        notes["range"] = "inside previous day range"
    if price > levels.get("orb_high", price + 1):
        notes["orb"] = "ORB high breakout"
    elif price < levels.get("orb_low", price - 1):
        notes["orb"] = "ORB low breakdown"
    if price > levels.get("tc", price + 1):
        notes["cpr"] = "above CPR"
    elif price < levels.get("bc", price - 1):
        notes["cpr"] = "below CPR"
    else:
        notes["cpr"] = "inside CPR"
    if price > levels.get("vwap", price):
        notes["vwap"] = "above VWAP"
    else:
        notes["vwap"] = "below VWAP"
    return notes
