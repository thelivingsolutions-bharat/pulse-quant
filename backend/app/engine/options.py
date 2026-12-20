"""Option chain intelligence: PCR, max pain, walls, OI buildup, IV skew, Greeks."""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence

from app.models import OIBuildup, OptionChainSnapshot, OptionStrike


def classify_oi_buildup(price_change: float, oi_change: float) -> OIBuildup:
    if abs(price_change) < 1e-9 or abs(oi_change) < 1e-9:
        return OIBuildup.NEUTRAL
    if price_change > 0 and oi_change > 0:
        return OIBuildup.LONG_BUILDUP
    if price_change < 0 and oi_change > 0:
        return OIBuildup.SHORT_BUILDUP
    if price_change > 0 and oi_change < 0:
        return OIBuildup.SHORT_COVERING
    if price_change < 0 and oi_change < 0:
        return OIBuildup.LONG_UNWINDING
    return OIBuildup.NEUTRAL


def put_call_ratio(strikes: Sequence[OptionStrike]) -> float:
    call_oi = sum(s.call_oi for s in strikes)
    put_oi = sum(s.put_oi for s in strikes)
    if call_oi <= 0:
        return 0.0
    return put_oi / call_oi


def max_pain(strikes: Sequence[OptionStrike]) -> float:
    if not strikes:
        return 0.0
    strike_prices = [s.strike for s in strikes]
    best_strike = strike_prices[0]
    best_pain = float("inf")
    for expiry_price in strike_prices:
        pain = 0.0
        for row in strikes:
            pain += max(0.0, expiry_price - row.strike) * row.call_oi
            pain += max(0.0, row.strike - expiry_price) * row.put_oi
        if pain < best_pain:
            best_pain = pain
            best_strike = expiry_price
    return best_strike


def oi_walls(strikes: Sequence[OptionStrike], spot: Optional[float] = None) -> Dict[str, float]:
    if not strikes:
        return {"call_wall": 0.0, "put_wall": 0.0}
    call_pool = [s for s in strikes if spot is None or s.strike >= spot] or list(strikes)
    put_pool = [s for s in strikes if spot is None or s.strike <= spot] or list(strikes)
    call_wall = max(call_pool, key=lambda s: s.call_oi).strike
    put_wall = max(put_pool, key=lambda s: s.put_oi).strike
    return {"call_wall": call_wall, "put_wall": put_wall}


def atm_strike(spot: float, strikes: Sequence[OptionStrike]) -> Optional[OptionStrike]:
    if not strikes:
        return None
    return min(strikes, key=lambda s: abs(s.strike - spot))


def iv_skew(strikes: Sequence[OptionStrike], spot: float) -> float:
    if not strikes:
        return 0.0
    otm_puts = [s.put_iv for s in strikes if s.strike < spot and s.put_iv > 0]
    otm_calls = [s.call_iv for s in strikes if s.strike > spot and s.call_iv > 0]
    if not otm_puts or not otm_calls:
        return 0.0
    return (sum(otm_puts) / len(otm_puts)) - (sum(otm_calls) / len(otm_calls))


def vix_regime(india_vix: float) -> str:
    if india_vix < 12:
        return "low_vol"
    if india_vix < 16:
        return "normal"
    if india_vix < 22:
        return "elevated"
    return "high_vol"


def select_strike(
    strikes: Sequence[OptionStrike],
    spot: float,
    direction: str,
    prefer_delta: float = 0.45,
) -> Optional[OptionStrike]:
    if not strikes:
        return None
    if direction.upper() in {"CALL", "LONG"}:
        candidates = [s for s in strikes if s.strike >= spot * 0.995]
        if not candidates:
            candidates = list(strikes)
        return min(candidates, key=lambda s: abs(abs(s.call_delta) - prefer_delta) + abs(s.strike - spot) / max(spot, 1) * 0.15)
    candidates = [s for s in strikes if s.strike <= spot * 1.005]
    if not candidates:
        candidates = list(strikes)
    return min(candidates, key=lambda s: abs(abs(s.put_delta) - prefer_delta) + abs(s.strike - spot) / max(spot, 1) * 0.15)


def annotate_buildup(strikes: Iterable[OptionStrike], spot_change: float) -> List[OptionStrike]:
    annotated: List[OptionStrike] = []
    for row in strikes:
        call_px_change = spot_change
        put_px_change = -spot_change
        annotated.append(
            row.model_copy(
                update={
                    "call_buildup": classify_oi_buildup(call_px_change, row.call_oi_change),
                    "put_buildup": classify_oi_buildup(put_px_change, row.put_oi_change),
                }
            )
        )
    return annotated


def summarize_chain(snapshot: OptionChainSnapshot) -> str:
    pcr_tone = "put-heavy" if snapshot.pcr >= 1.1 else "call-heavy" if snapshot.pcr <= 0.85 else "balanced"
    return (
        f"PCR {snapshot.pcr:.2f} ({pcr_tone}), Max Pain {snapshot.max_pain:.0f}, "
        f"Call wall {snapshot.call_wall:.0f}, Put wall {snapshot.put_wall:.0f}, "
        f"ATM IV {snapshot.atm_iv:.1f}, IV skew {snapshot.iv_skew:.2f}, VIX {snapshot.vix_regime}"
    )


def option_confirmation_score(
    snapshot: OptionChainSnapshot,
    direction: str,
) -> Dict[str, float | str | List[str]]:
    reasons: List[str] = []
    score = 8.0
    bullish = direction.upper() in {"CALL", "LONG"}

    if bullish:
        if snapshot.pcr >= 1.05:
            score += 4
            reasons.append(f"PCR {snapshot.pcr:.2f} supports bullish bias")
        elif snapshot.pcr < 0.8:
            score -= 3
            reasons.append(f"PCR {snapshot.pcr:.2f} is call-crowded")
        if snapshot.spot >= snapshot.put_wall:
            score += 3
            reasons.append(f"Spot holding above put wall {snapshot.put_wall:.0f}")
        if snapshot.spot > snapshot.max_pain:
            score += 2
            reasons.append("Spot trading above max pain")
        if snapshot.pcr_shift > 0.03:
            score += 2
            reasons.append("Intraday PCR rising")
    else:
        if snapshot.pcr <= 0.9:
            score += 4
            reasons.append(f"PCR {snapshot.pcr:.2f} supports bearish bias")
        elif snapshot.pcr > 1.2:
            score -= 3
            reasons.append(f"PCR {snapshot.pcr:.2f} is put-crowded")
        if snapshot.spot <= snapshot.call_wall:
            score += 3
            reasons.append(f"Spot capped by call wall {snapshot.call_wall:.0f}")
        if snapshot.spot < snapshot.max_pain:
            score += 2
            reasons.append("Spot trading below max pain")
        if snapshot.pcr_shift < -0.03:
            score += 2
            reasons.append("Intraday PCR falling")

    if snapshot.vix_regime == "high_vol":
        score -= 3
        reasons.append("India VIX high-vol regime — size and conviction reduced")
    elif snapshot.vix_regime == "low_vol":
        score += 1
        reasons.append("India VIX subdued — cleaner directional follow-through")

    if abs(snapshot.iv_skew) > 2.5:
        reasons.append(f"IV skew {snapshot.iv_skew:.2f} indicates wing demand")

    score = max(0.0, min(20.0, score))
    return {"score": score, "reasons": reasons, "summary": summarize_chain(snapshot)}
