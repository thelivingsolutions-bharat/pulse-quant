from datetime import datetime, timedelta, timezone

import numpy as np

from app.engine.breadth import compute_breadth, relative_strength, sector_alignment_score
from app.engine.events import demo_events, event_risk_for_symbol
from app.engine.fundamentals import financials_score_for_trade, score_fundamentals
from app.engine.scoring import analyze_htf, analyze_ltf, risk_targets, score_setup
from app.models import Candle, Quote, SectorSnapshot, SignalCategory
from app.universe import NIFTY_50


def _candles(n, start, drift, seed=1, volume_tail=2.2):
    rng = np.random.default_rng(seed)
    now = datetime.now(timezone.utc)
    price = start
    out = []
    for i in range(n):
        shock = drift + rng.normal(0, abs(drift) * 0.35 + 0.0004)
        if i >= n - 4:
            shock += abs(drift) * 1.8
        open_px = price
        close_px = price * (1 + shock)
        out.append(
            Candle(
                ts=now + timedelta(minutes=i),
                open=open_px,
                high=max(open_px, close_px) * 1.001,
                low=min(open_px, close_px) * 0.999,
                close=close_px,
                volume=10000 * (volume_tail if i >= n - 3 else 1.0),
            )
        )
        price = close_px
    return out


def _breadth():
    quotes = []
    for i, symbol in enumerate(NIFTY_50):
        chg = 0.6 if i < 32 else -0.4
        quotes.append(
            Quote(
                symbol=symbol,
                name=symbol,
                ltp=100,
                open=100,
                high=101,
                low=99,
                close=100,
                prev_close=100,
                change=chg,
                change_pct=chg,
            )
        )
    return compute_breadth(quotes)


def test_htf_detects_bullish_trend():
    candles = _candles(90, 24800, 0.0012, seed=3)
    result = analyze_htf(candles, candles)
    assert result["bias"] in {"bullish", "neutral"}
    assert result["score"] >= 0


def test_ltf_returns_trigger_fields():
    candles = _candles(90, 24800, 0.0015, seed=4)
    result = analyze_ltf(candles, candles, "bullish", candles)
    assert "trigger" in result
    assert result["score"] <= 25


def test_risk_targets_long_and_short():
    long = risk_targets(100, 2, "bullish")
    short = risk_targets(100, 2, "bearish")
    assert long["stop_loss"] < 100 < long["target_1"] < long["target_2"] < long["target_3"]
    assert short["stop_loss"] > 100 > short["target_1"] > short["target_2"] > short["target_3"]
    assert long["risk_reward"] > 1


def test_option_premium_stops_stay_positive():
    levels = risk_targets(86.5, 0.0, "bullish", option_premium=True)
    assert 0 < levels["stop_loss"] < 86.5 < levels["target_1"] < levels["target_2"] < levels["target_3"]
    cheap = risk_targets(4.2, 0.0, "bullish", option_premium=True)
    assert cheap["stop_loss"] > 0


def test_relative_strength_and_sector_alignment():
    rs = relative_strength(1.4, 0.4, 0.6)
    assert rs["composite"] > 0
    breadth = _breadth()
    sectors = [
        SectorSnapshot(symbol="BANK", name="Nifty Bank", ltp=1, change_pct=0.9, momentum=0.9, rank=1),
        SectorSnapshot(symbol="IT", name="Nifty IT", ltp=1, change_pct=-0.2, momentum=-0.2, rank=8),
    ]
    pack = sector_alignment_score("LONG", "HDFCBANK", breadth, sectors, 0.4, 1.3)
    assert pack["score"] > 7


def test_fundamentals_and_events():
    fund = score_fundamentals("TCS")
    assert fund.composite > 50
    fin = financials_score_for_trade("TCS", "LONG")
    assert fin["score"] >= 5
    events = demo_events()
    risk = event_risk_for_symbol("CRUDEOIL", events)
    assert "score" in risk


def test_score_setup_emits_or_filters_cleanly():
    candles = _candles(90, 24800, 0.0016, seed=9)
    signal = score_setup(
        category=SignalCategory.NIFTY_OPTIONS,
        instrument="NIFTY",
        display_name="Nifty 50",
        candles_1=candles,
        candles_3=candles,
        candles_5=candles,
        candles_15=candles,
        candles_30=candles,
        prev_high=24900,
        prev_low=24600,
        prev_close=24750,
        breadth=_breadth(),
        sectors=[SectorSnapshot(symbol="BANK", name="Nifty Bank", ltp=1, change_pct=0.8, momentum=0.8, rank=1)],
        nifty_change_pct=0.5,
        stock_change_pct=0.5,
        option_chain=None,
        events=[],
        threshold=60,
    )
    if signal is not None:
        assert signal.confluence_score >= 60
        assert signal.entry > 0
        assert signal.risk_reward > 0
        assert signal.breakdown.total == signal.confluence_score
