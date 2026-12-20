"""Market structure: swing points, BOS and CHoCH."""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

from app.models import Candle


def swing_points(candles: Sequence[Candle], left: int = 2, right: int = 2) -> Tuple[List[int], List[int]]:
    highs: List[int] = []
    lows: List[int] = []
    n = len(candles)
    for i in range(left, n - right):
        high = candles[i].high
        low = candles[i].low
        if all(high >= candles[i - j].high for j in range(1, left + 1)) and all(
            high > candles[i + j].high for j in range(1, right + 1)
        ):
            highs.append(i)
        if all(low <= candles[i - j].low for j in range(1, left + 1)) and all(
            low < candles[i + j].low for j in range(1, right + 1)
        ):
            lows.append(i)
    return highs, lows


def market_structure(candles: Sequence[Candle]) -> Dict[str, str]:
    if len(candles) < 12:
        return {"bias": "neutral", "event": "insufficient_data", "detail": "Not enough bars for structure"}
    highs, lows = swing_points(candles)
    if len(highs) < 2 or len(lows) < 2:
        return {"bias": "neutral", "event": "range", "detail": "Swing structure incomplete"}

    last_high = candles[highs[-1]].high
    prev_high = candles[highs[-2]].high
    last_low = candles[lows[-1]].low
    prev_low = candles[lows[-2]].low
    close = candles[-1].close

    hh = last_high > prev_high
    hl = last_low > prev_low
    lh = last_high < prev_high
    ll = last_low < prev_low

    if close > last_high and hh and hl:
        return {"bias": "bullish", "event": "BOS", "detail": "Bullish break of structure above last swing high"}
    if close < last_low and lh and ll:
        return {"bias": "bearish", "event": "BOS", "detail": "Bearish break of structure below last swing low"}
    if close > last_high and (lh or ll):
        return {"bias": "bullish", "event": "CHoCH", "detail": "Change of character: reclaim of swing high"}
    if close < last_low and (hh or hl):
        return {"bias": "bearish", "event": "CHoCH", "detail": "Change of character: loss of swing low"}
    if hh and hl:
        return {"bias": "bullish", "event": "HHHL", "detail": "Higher high / higher low structure"}
    if lh and ll:
        return {"bias": "bearish", "event": "LHLL", "detail": "Lower high / lower low structure"}
    return {"bias": "neutral", "event": "range", "detail": "Mixed swing structure"}
