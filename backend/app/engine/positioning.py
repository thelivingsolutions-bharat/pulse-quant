"""Index and stock option positioning for the next-session plan."""

from __future__ import annotations

import hashlib
import math
from typing import List, Sequence

from app.engine.options import atm_strike
from app.models import IndexOptionPositioning, OptionChainSnapshot, Quote, StockOptionPositioning


def expected_range(spot: float, atm_iv: float, days: float = 1.0) -> tuple[float, float]:
    move = spot * (max(atm_iv, 8.0) / 100.0) * math.sqrt(days / 252.0)
    return round(spot - move, 2), round(spot + move, 2)


def analyze_index_positioning(chain: OptionChainSnapshot) -> IndexOptionPositioning:
    low, high = expected_range(chain.spot, chain.atm_iv)
    pcr_trend = "rising" if chain.pcr_shift > 0.03 else "falling" if chain.pcr_shift < -0.03 else "stable"
    call_writing = "aggressive" if chain.call_wall >= chain.spot else "light"
    put_writing = "aggressive" if chain.put_wall <= chain.spot else "light"
    atm = atm_strike(chain.spot, chain.strikes)
    shift = "balanced"
    if atm:
        if atm.put_oi_change > abs(atm.call_oi_change) * 1.2 and atm.put_oi_change > 0:
            shift = "put writing at ATM — support being defended"
        elif atm.call_oi_change > abs(atm.put_oi_change) * 1.2 and atm.call_oi_change > 0:
            shift = "call writing at ATM — upside being capped"
        elif atm.call_oi_change < 0 and chain.spot >= chain.max_pain:
            shift = "call unwinding — short covering fuel"
        elif atm.put_oi_change < 0 and chain.spot <= chain.max_pain:
            shift = "put unwinding — downside hedge coming off"
    summary = (
        f"{chain.underlying} PCR {chain.pcr:.2f} ({pcr_trend}), max pain {chain.max_pain:.0f}, "
        f"put wall {chain.put_wall:.0f}, call wall {chain.call_wall:.0f}, expected range {low:.0f}-{high:.0f}"
    )
    return IndexOptionPositioning(
        underlying=chain.underlying,
        spot=chain.spot,
        pcr=chain.pcr,
        pcr_trend=pcr_trend,
        max_pain=chain.max_pain,
        call_wall=chain.call_wall,
        put_wall=chain.put_wall,
        iv_skew=chain.iv_skew,
        atm_iv=chain.atm_iv,
        expected_range_low=low,
        expected_range_high=high,
        call_writing=call_writing,
        put_writing=put_writing,
        aggressive_shift=shift,
        summary=summary,
    )


def synthesize_stock_positioning(quote: Quote, seed: int) -> StockOptionPositioning:
    # Deterministic demo F&O positioning derived from the cash tape.
    drift = quote.change_pct
    pcr = max(0.55, min(1.55, 1.0 + drift / 8.0 + ((seed % 17) - 8) / 80.0))
    call_oi_change = (18000 + (seed % 9000)) * (1 if drift < 0.15 else -1 if drift > 0.8 else 0.4)
    put_oi_change = (16000 + (seed % 7000)) * (1 if drift > -0.1 else -0.6)
    unusual = abs(drift) >= 1.1 or abs(call_oi_change) + abs(put_oi_change) > 42000
    if drift > 0.4 and put_oi_change > 0 and call_oi_change <= 0:
        buildup = "Long Buildup"
        bias = "LONG"
        score = 72 + min(12.0, drift * 4)
    elif drift > 0.3 and call_oi_change < 0:
        buildup = "Short Covering"
        bias = "LONG"
        score = 66 + min(10.0, drift * 3)
    elif drift < -0.4 and call_oi_change > 0:
        buildup = "Short Buildup"
        bias = "SHORT"
        score = 70 + min(12.0, abs(drift) * 4)
    elif drift < -0.3 and put_oi_change < 0:
        buildup = "Long Unwinding"
        bias = "SHORT"
        score = 62 + min(8.0, abs(drift) * 3)
    else:
        buildup = "Neutral"
        bias = "NEUTRAL"
        score = 48 + abs(drift) * 4
    if unusual:
        score += 4
    score = round(max(0.0, min(100.0, score)), 1)
    summary = f"{quote.symbol} {buildup} · PCR {pcr:.2f} · ΔCall OI {call_oi_change:.0f} · ΔPut OI {put_oi_change:.0f}"
    return StockOptionPositioning(
        symbol=quote.symbol,
        spot=quote.ltp,
        change_pct=quote.change_pct,
        pcr=round(pcr, 2),
        call_oi_change=round(call_oi_change, 0),
        put_oi_change=round(put_oi_change, 0),
        buildup=buildup,
        unusual_oi=unusual,
        bias=bias,
        score=score,
        summary=summary,
    )


def rank_stock_positioning(quotes: Sequence[Quote]) -> List[StockOptionPositioning]:
    rows = [
        synthesize_stock_positioning(quote, int(hashlib.md5(quote.symbol.encode()).hexdigest()[:8], 16) % 10_000)
        for quote in quotes
    ]
    rows.sort(key=lambda row: (row.unusual_oi, row.score), reverse=True)
    return rows
