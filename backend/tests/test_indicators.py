import numpy as np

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
    sma,
    squeeze_state,
    supertrend,
    vwap,
)
from app.engine.levels import central_pivot_range, opening_range, previous_day_levels
from app.engine.structure import market_structure
from app.models import Candle
from datetime import datetime, timedelta, timezone


def _trend(n=80, start=100.0, step=0.4):
    close = np.array([start + i * step for i in range(n)], dtype=float)
    high = close + 0.3
    low = close - 0.3
    volume = np.linspace(1000, 2500, n)
    return high, low, close, volume


def test_sma_and_ema_track_trend():
    close = np.arange(1, 31, dtype=float)
    sma_vals = sma(close, 5)
    ema_vals = ema(close, 5)
    assert np.isnan(sma_vals[3])
    assert abs(sma_vals[-1] - 28.0) < 1e-9
    assert ema_vals[-1] > ema_vals[-5]


def test_rsi_bounds_and_uptrend():
    _, _, close, _ = _trend()
    values = rsi(close, 14)
    last = last_valid(values)
    assert last is not None
    assert 70 < last <= 100


def test_atr_positive():
    high, low, close, _ = _trend()
    values = atr(high, low, close, 14)
    assert last_valid(values) > 0


def test_macd_hist_positive_in_uptrend():
    _, _, close, _ = _trend(120, step=0.6)
    pack = macd(close)
    assert last_valid(pack["macd"]) > 0
    assert last_valid(pack["hist"]) is not None


def test_vwap_between_low_and_high():
    high, low, close, volume = _trend()
    values = vwap(high, low, close, volume)
    assert low.min() <= values[-1] <= high.max()


def test_relative_volume_detects_surge():
    volume = np.array([100.0] * 25 + [300.0])
    rvol = relative_volume(volume, 20)
    assert rvol[-1] > 2.0


def test_supertrend_bullish_on_uptrend():
    high, low, close, _ = _trend(100, step=0.8)
    pack = supertrend(high, low, close)
    assert pack["direction"][-1] == 1
    assert last_valid(pack["supertrend"]) < close[-1]


def test_adx_higher_in_trend_than_chop():
    high, low, close, _ = _trend(120, step=0.7)
    trend_adx = last_valid(adx(high, low, close)["adx"])
    rng = np.random.default_rng(7)
    chop = 100 + np.cumsum(rng.normal(0, 0.15, 120))
    chop_adx = last_valid(adx(chop + 0.2, chop - 0.2, chop)["adx"])
    assert trend_adx is not None and chop_adx is not None
    assert trend_adx > chop_adx


def test_ema_stack_bias_bullish():
    _, _, close, _ = _trend(80, step=0.5)
    bias, strength = ema_stack_bias(close)
    assert bias == "bullish"
    assert strength > 0


def test_bollinger_and_squeeze_shapes():
    high, low, close, _ = _trend()
    bb = bollinger(close)
    sq = squeeze_state(high, low, close)
    assert bb["upper"][-1] > bb["lower"][-1]
    assert sq["squeeze_on"].shape == close.shape


def test_cpr_and_previous_day_levels():
    cpr = central_pivot_range(110, 100, 108)
    assert cpr["pivot"] == (110 + 100 + 108) / 3
    assert cpr["tc"] >= cpr["bc"]
    pd = previous_day_levels(110, 100, 108)
    assert pd["pdh"] == 110 and pd["pdl"] == 100 and pd["pdc"] == 108


def test_opening_range_and_structure():
    now = datetime.now(timezone.utc)
    candles = []
    price = 100.0
    for i in range(40):
        price += 0.6 if i > 10 else 0.1
        candles.append(
            Candle(
                ts=now + timedelta(minutes=5 * i),
                open=price - 0.2,
                high=price + 0.4,
                low=price - 0.5,
                close=price,
                volume=1000 + i * 10,
            )
        )
    orb = opening_range(candles, bars=3)
    assert orb["orb_high"] >= orb["orb_low"]
    structure = market_structure(candles)
    assert structure["bias"] in {"bullish", "bearish", "neutral"}
