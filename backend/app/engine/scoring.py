"""Multi-timeframe confluence scoring and high-conviction signal construction."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence
from uuid import uuid4

import numpy as np

from app.engine.breadth import sector_alignment_score
from app.engine.events import event_risk_for_symbol
from app.engine.fundamentals import financials_score_for_trade
from app.engine.indicators import (
    adx,
    atr,
    bollinger,
    ema,
    ema_stack_bias,
    last_valid,
    macd,
    relative_volume,
    rsi,
    squeeze_state,
    stochastic,
    supertrend,
)
from app.engine.levels import (
    central_pivot_range,
    classify_level_context,
    opening_range,
    previous_day_levels,
    session_vwap_levels,
)
from app.engine.options import option_confirmation_score, select_strike
from app.engine.structure import market_structure
from app.models import (
    BreadthSnapshot,
    Candle,
    Direction,
    MarketEvent,
    OptionChainSnapshot,
    ScoreBreakdown,
    SectorSnapshot,
    SignalCategory,
    TradeSignal,
)


def _ohlc(candles: Sequence[Candle]):
    high = np.array([c.high for c in candles], dtype=float)
    low = np.array([c.low for c in candles], dtype=float)
    close = np.array([c.close for c in candles], dtype=float)
    volume = np.array([max(c.volume, 1.0) for c in candles], dtype=float)
    return high, low, close, volume


def analyze_htf(candles_15: Sequence[Candle], candles_30: Sequence[Candle]) -> Dict[str, object]:
    reasons: List[str] = []
    score = 8.0
    primary = candles_15 if len(candles_15) >= 40 else candles_30
    if len(primary) < 30:
        return {"bias": "neutral", "score": 6.0, "reasons": ["Insufficient HTF history"], "adx": 0.0, "regime": "unknown"}

    high, low, close, _ = _ohlc(primary)
    stack_bias, stack_strength = ema_stack_bias(close)
    st = supertrend(high, low, close)
    adx_pack = adx(high, low, close)
    structure = market_structure(primary)
    adx_val = last_valid(adx_pack["adx"]) or 0.0
    st_dir = float(st["direction"][-1])
    regime = "trending" if adx_val >= 22 else "choppy" if adx_val < 16 else "neutral"

    if stack_bias == "bullish":
        score += 5 * max(stack_strength, 0.4)
        reasons.append("15m EMA stack bullish")
    elif stack_bias == "bearish":
        score += 5 * max(abs(stack_strength), 0.4)
        reasons.append("15m EMA stack bearish")

    if st_dir > 0 and stack_bias != "bearish":
        score += 3
        reasons.append("SuperTrend bullish")
    elif st_dir < 0 and stack_bias != "bullish":
        score += 3
        reasons.append("SuperTrend bearish")

    if structure["bias"] == stack_bias and structure["event"] in {"BOS", "CHoCH", "HHHL", "LHLL"}:
        score += 4
        reasons.append(structure["detail"])

    if regime == "choppy":
        score -= 6
        reasons.append(f"ADX {adx_val:.1f} — choppy regime filter")
    elif regime == "trending":
        score += 3
        reasons.append(f"ADX {adx_val:.1f} confirms trend regime")

    # 30m confirmation
    if len(candles_30) >= 30:
        _, _, close30, _ = _ohlc(candles_30)
        bias30, _ = ema_stack_bias(close30)
        if bias30 == stack_bias and bias30 != "neutral":
            score += 2
            reasons.append("30m trend aligned with 15m")

    bias = stack_bias
    if st_dir < 0 and stack_bias == "bullish":
        bias = "neutral"
    if st_dir > 0 and stack_bias == "bearish":
        bias = "neutral"

    return {
        "bias": bias,
        "score": float(max(0.0, min(25.0, score))),
        "reasons": reasons,
        "adx": adx_val,
        "regime": regime,
        "structure": structure,
        "supertrend_dir": st_dir,
    }


def analyze_ltf(
    candles_5: Sequence[Candle],
    candles_1: Sequence[Candle],
    htf_bias: str,
    candles_3: Sequence[Candle] | None = None,
) -> Dict[str, object]:
    reasons: List[str] = []
    score = 6.0
    trigger = "none"
    direction = "neutral"
    if len(candles_5) < 30:
        return {"score": 5.0, "trigger": trigger, "direction": direction, "reasons": ["Insufficient LTF history"], "atr": 0.0}

    high, low, close, volume = _ohlc(candles_5)
    rvol = last_valid(relative_volume(volume, 20)) or 1.0
    rsi_val = last_valid(rsi(close, 14)) or 50.0
    macd_pack = macd(close)
    hist = last_valid(macd_pack["hist"]) or 0.0
    prev_hist = float(macd_pack["hist"][-2]) if len(macd_pack["hist"]) > 1 and not np.isnan(macd_pack["hist"][-2]) else 0.0
    stoch = stochastic(high, low, close)
    stoch_k = last_valid(stoch["k"]) or 50.0
    squeeze = squeeze_state(high, low, close)
    bb = bollinger(close)
    atr_val = last_valid(atr(high, low, close, 14)) or 0.0
    levels = session_vwap_levels(candles_5)
    price = float(close[-1])
    ema9 = last_valid(ema(close, 9)) or price
    squeeze_recent = bool(np.any(squeeze["squeeze_on"][-8:-1])) if len(close) > 8 else False
    squeeze_now = bool(squeeze["squeeze_on"][-1]) if not np.isnan(bb["upper"][-1]) else False

    bullish_momo = rsi_val > 55 and hist > 0 and hist >= prev_hist and stoch_k > 40
    bearish_momo = rsi_val < 45 and hist < 0 and hist <= prev_hist and stoch_k < 60

    if rvol >= 1.6:
        score += 4
        reasons.append(f"RVOL surge {rvol:.2f}x")
    elif rvol >= 1.25:
        score += 2
        reasons.append(f"RVOL elevated {rvol:.2f}x")

    if squeeze_recent and not squeeze_now and price > float(bb["upper"][-1]) and bullish_momo:
        score += 8
        trigger = "squeeze_breakout_long"
        direction = "bullish"
        reasons.append("Bollinger/Keltner squeeze release to the upside")
    elif squeeze_recent and not squeeze_now and price < float(bb["lower"][-1]) and bearish_momo:
        score += 8
        trigger = "squeeze_breakout_short"
        direction = "bearish"
        reasons.append("Bollinger/Keltner squeeze release to the downside")
    elif htf_bias == "bullish" and price >= levels["vwap"] and abs(price - levels["vwap"]) / max(price, 1) < 0.0025 and bullish_momo:
        score += 7
        trigger = "vwap_pullback_long"
        direction = "bullish"
        reasons.append("Pullback hold at VWAP with momentum re-ignition")
    elif htf_bias == "bearish" and price <= levels["vwap"] and abs(price - levels["vwap"]) / max(price, 1) < 0.0025 and bearish_momo:
        score += 7
        trigger = "vwap_pullback_short"
        direction = "bearish"
        reasons.append("Pullback rejection at VWAP with downside momentum")
    elif htf_bias == "bullish" and price > ema9 and bullish_momo:
        score += 5
        trigger = "momentum_ignition_long"
        direction = "bullish"
        reasons.append("LTF momentum ignition: RSI/MACD/Stoch aligned long")
    elif htf_bias == "bearish" and price < ema9 and bearish_momo:
        score += 5
        trigger = "momentum_ignition_short"
        direction = "bearish"
        reasons.append("LTF momentum ignition: RSI/MACD/Stoch aligned short")

    if candles_1 and len(candles_1) >= 10:
        c1 = np.array([c.close for c in candles_1], dtype=float)
        if direction == "bullish" and c1[-1] > c1[-3]:
            score += 2
            reasons.append("1m continuation confirming early move")
        elif direction == "bearish" and c1[-1] < c1[-3]:
            score += 2
            reasons.append("1m continuation confirming early move")

    if candles_3 and len(candles_3) >= 10:
        c3 = np.array([c.close for c in candles_3], dtype=float)
        if direction == "bullish" and c3[-1] > c3[-4]:
            score += 1.5
            reasons.append("3m continuation confirming early move")
        elif direction == "bearish" and c3[-1] < c3[-4]:
            score += 1.5
            reasons.append("3m continuation confirming early move")

    if direction == "neutral":
        score = min(score, 10.0)
        reasons.append("No clean LTF early-move trigger")

    return {
        "score": float(max(0.0, min(25.0, score))),
        "trigger": trigger,
        "direction": direction,
        "reasons": reasons,
        "atr": atr_val,
        "rvol": rvol,
        "rsi": rsi_val,
        "vwap": levels["vwap"],
        "price": price,
    }


def build_levels_context(candles_5: Sequence[Candle], prev_high: float, prev_low: float, prev_close: float) -> Dict[str, object]:
    cpr = central_pivot_range(prev_high, prev_low, prev_close)
    pd = previous_day_levels(prev_high, prev_low, prev_close)
    orb = opening_range(candles_5, bars=3)
    vwap_lvls = session_vwap_levels(candles_5)
    merged = {**cpr, **pd, **orb, **vwap_lvls}
    price = candles_5[-1].close if candles_5 else prev_close
    notes = classify_level_context(price, merged)
    return {"levels": merged, "notes": notes}


def risk_targets(entry: float, atr_val: float, direction: str, option_premium: bool = False) -> Dict[str, float]:
    if option_premium:
        stop_dist = min(max(entry * 0.22, 3.0), max(entry * 0.45, 3.0))
        stop_dist = min(stop_dist, max(entry - 0.5, 0.5))
    else:
        stop_dist = max(atr_val * 1.15, entry * 0.0035)
    if direction in {"bullish", "LONG", "CALL"}:
        sl = entry - stop_dist
        t1 = entry + stop_dist * 1.5
        t2 = entry + stop_dist * 2.2
        t3 = entry + stop_dist * 3.0
    else:
        sl = entry + stop_dist
        t1 = entry - stop_dist * 1.5
        t2 = entry - stop_dist * 2.2
        t3 = entry - stop_dist * 3.0
    if option_premium:
        sl = max(0.5, sl)
        t1 = max(0.5, t1)
        t2 = max(0.5, t2)
        t3 = max(0.5, t3)
    rr = abs(t2 - entry) / max(abs(entry - sl), 1e-9)
    return {"stop_loss": sl, "target_1": t1, "target_2": t2, "target_3": t3, "risk_reward": rr}


def score_setup(
    *,
    category: SignalCategory,
    instrument: str,
    display_name: str,
    candles_1: Sequence[Candle],
    candles_3: Sequence[Candle],
    candles_5: Sequence[Candle],
    candles_15: Sequence[Candle],
    candles_30: Sequence[Candle],
    prev_high: float,
    prev_low: float,
    prev_close: float,
    breadth: BreadthSnapshot,
    sectors: Sequence[SectorSnapshot],
    nifty_change_pct: float,
    stock_change_pct: float,
    option_chain: Optional[OptionChainSnapshot],
    events: Sequence[MarketEvent],
    threshold: float,
) -> Optional[TradeSignal]:
    htf = analyze_htf(candles_15, candles_30)
    ltf = analyze_ltf(candles_5, candles_1, str(htf["bias"]), candles_3)
    if ltf["direction"] == "neutral" or htf["bias"] == "neutral":
        return None
    if ltf["direction"] != htf["bias"]:
        return None

    levels = build_levels_context(candles_5, prev_high, prev_low, prev_close)
    reasons: List[str] = []
    reasons.extend(htf["reasons"])  # type: ignore[arg-type]
    reasons.extend(ltf["reasons"])  # type: ignore[arg-type]
    reasons.extend(list(levels["notes"].values()))  # type: ignore[union-attr]

    option_score = 10.0
    option_reasons: List[str] = []
    strike = None
    option_type = None
    expiry = None
    entry = float(ltf["price"])
    if option_chain is not None:
        opt = option_confirmation_score(option_chain, "CALL" if ltf["direction"] == "bullish" else "PUT")
        option_score = float(opt["score"])
        option_reasons = list(opt["reasons"])  # type: ignore[arg-type]
        chosen = select_strike(option_chain.strikes, option_chain.spot, "CALL" if ltf["direction"] == "bullish" else "PUT")
        if chosen:
            strike = chosen.strike
            option_type = "CE" if ltf["direction"] == "bullish" else "PE"
            expiry = option_chain.expiry
            entry = chosen.call_ltp if option_type == "CE" else chosen.put_ltp
            reasons.append(
                f"Selected {int(strike)} {option_type} Δ "
                f"{(chosen.call_delta if option_type == 'CE' else chosen.put_delta):.2f}"
            )
    reasons.extend(option_reasons)

    if category == SignalCategory.INTRADAY_STOCKS:
        sector_pack = sector_alignment_score(
            "LONG" if ltf["direction"] == "bullish" else "SHORT",
            instrument,
            breadth,
            sectors,
            nifty_change_pct,
            stock_change_pct,
        )
        fin = financials_score_for_trade(instrument, "LONG" if ltf["direction"] == "bullish" else "SHORT")
        financials = float(fin["score"])
        reasons.append(f"Fundamental composite {fin['composite']}: {fin['notes']}")
    else:
        sector_pack = sector_alignment_score(
            "LONG" if ltf["direction"] == "bullish" else "SHORT",
            "HDFCBANK" if instrument in {"NIFTY", "SENSEX", "BANKNIFTY"} else instrument,
            breadth,
            sectors,
            nifty_change_pct,
            nifty_change_pct,
        )
        financials = 6.5 if category != SignalCategory.CRUDE_OIL else 7.0
        if category == SignalCategory.CRUDE_OIL:
            reasons.append("Crude setup scored on MCX session structure and inventory/macro tape")
            option_score = max(option_score, 12.0)

    sector_score = float(sector_pack["score"])
    reasons.extend(list(sector_pack["reasons"]))  # type: ignore[arg-type]

    event_pack = event_risk_for_symbol(instrument, events)
    news_score = float(event_pack["score"])
    reasons.extend(list(event_pack["reasons"]))  # type: ignore[arg-type]
    if event_pack["gating"]:
        return None

    total = (
        float(htf["score"])
        + float(ltf["score"])
        + option_score
        + sector_score
        + financials
        + news_score
    )
    if total < threshold:
        return None

    direction = Direction.CALL if option_type == "CE" else Direction.PUT if option_type == "PE" else (
        Direction.LONG if ltf["direction"] == "bullish" else Direction.SHORT
    )
    if option_type is None:
        targets = risk_targets(entry, float(ltf["atr"]), str(ltf["direction"]))
    else:
        # Long CE/PE premium: stop is always below entry, targets above.
        targets = risk_targets(entry, 0.0, "bullish", option_premium=True)
    breakdown = ScoreBreakdown(
        htf_trend=round(float(htf["score"]), 1),
        ltf_trigger=round(float(ltf["score"]), 1),
        option_chain=round(option_score, 1),
        sector_breadth=round(sector_score, 1),
        financials=round(financials, 1),
        news_event=round(news_score, 1),
        total=round(total, 1),
        reasons=reasons[:12],
    )
    return TradeSignal(
        id=str(uuid4()),
        category=category,
        instrument=instrument,
        display_name=display_name,
        direction=direction,
        strike=strike,
        option_type=option_type,
        expiry=expiry,
        entry=round(entry, 2),
        stop_loss=round(targets["stop_loss"], 2),
        target_1=round(targets["target_1"], 2),
        target_2=round(targets["target_2"], 2),
        target_3=round(targets["target_3"], 2),
        risk_reward=round(targets["risk_reward"], 2),
        confluence_score=round(total, 1),
        htf_bias=str(htf["bias"]),
        ltf_trigger=str(ltf["trigger"]),
        breakdown=breakdown,
        reasons=reasons[:10],
        generated_at=datetime.now(timezone.utc),
    )
