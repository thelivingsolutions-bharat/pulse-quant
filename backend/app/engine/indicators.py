"""Technical indicators implemented with NumPy for deterministic unit tests."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np


def _as_array(values) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1:
        raise ValueError("indicator inputs must be 1-dimensional")
    return arr


def sma(values, period: int) -> np.ndarray:
    data = _as_array(values)
    out = np.full_like(data, np.nan)
    if period <= 0 or len(data) < period:
        return out
    kernel = np.ones(period) / period
    out[period - 1 :] = np.convolve(data, kernel, mode="valid")
    return out


def ema(values, period: int) -> np.ndarray:
    data = _as_array(values)
    out = np.full_like(data, np.nan)
    if period <= 0 or len(data) == 0:
        return out
    alpha = 2.0 / (period + 1.0)
    seed_end = min(period, len(data))
    out[seed_end - 1] = np.mean(data[:seed_end])
    for i in range(seed_end, len(data)):
        out[i] = alpha * data[i] + (1.0 - alpha) * out[i - 1]
    return out


def rsi(close, period: int = 14) -> np.ndarray:
    data = _as_array(close)
    out = np.full_like(data, np.nan)
    if len(data) <= period:
        return out
    delta = np.diff(data)
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])
    if avg_loss == 0:
        out[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        out[period] = 100.0 - (100.0 / (1.0 + rs))
    for i in range(period, len(delta)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            out[i + 1] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i + 1] = 100.0 - (100.0 / (1.0 + rs))
    return out


def true_range(high, low, close) -> np.ndarray:
    h = _as_array(high)
    l = _as_array(low)
    c = _as_array(close)
    prev_close = np.roll(c, 1)
    prev_close[0] = c[0]
    return np.maximum(h - l, np.maximum(np.abs(h - prev_close), np.abs(l - prev_close)))


def atr(high, low, close, period: int = 14) -> np.ndarray:
    tr = true_range(high, low, close)
    out = np.full_like(tr, np.nan)
    if len(tr) < period:
        return out
    out[period - 1] = np.mean(tr[:period])
    for i in range(period, len(tr)):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return out


def macd(close, fast: int = 12, slow: int = 26, signal: int = 9) -> Dict[str, np.ndarray]:
    data = _as_array(close)
    macd_line = ema(data, fast) - ema(data, slow)
    signal_line = ema(np.nan_to_num(macd_line, nan=0.0), signal)
    # Keep NaNs until slow EMA is defined.
    signal_line[: slow - 1] = np.nan
    hist = macd_line - signal_line
    return {"macd": macd_line, "signal": signal_line, "hist": hist}


def stochastic(high, low, close, k_period: int = 14, d_period: int = 3) -> Dict[str, np.ndarray]:
    h = _as_array(high)
    l = _as_array(low)
    c = _as_array(close)
    k = np.full_like(c, np.nan)
    for i in range(k_period - 1, len(c)):
        highest = np.max(h[i - k_period + 1 : i + 1])
        lowest = np.min(l[i - k_period + 1 : i + 1])
        denom = highest - lowest
        k[i] = 50.0 if denom == 0 else 100.0 * (c[i] - lowest) / denom
    d = sma(np.nan_to_num(k, nan=50.0), d_period)
    d[: k_period + d_period - 2] = np.nan
    return {"k": k, "d": d}


def bollinger(close, period: int = 20, num_std: float = 2.0) -> Dict[str, np.ndarray]:
    data = _as_array(close)
    mid = sma(data, period)
    std = np.full_like(data, np.nan)
    for i in range(period - 1, len(data)):
        std[i] = np.std(data[i - period + 1 : i + 1], ddof=0)
    upper = mid + num_std * std
    lower = mid - num_std * std
    width = (upper - lower) / np.where(mid == 0, np.nan, mid)
    return {"mid": mid, "upper": upper, "lower": lower, "width": width}


def keltner(high, low, close, period: int = 20, atr_mult: float = 1.5) -> Dict[str, np.ndarray]:
    mid = ema(close, period)
    atr_vals = atr(high, low, close, period)
    upper = mid + atr_mult * atr_vals
    lower = mid - atr_mult * atr_vals
    return {"mid": mid, "upper": upper, "lower": lower}


def squeeze_state(high, low, close, bb_period: int = 20, kc_period: int = 20) -> Dict[str, np.ndarray]:
    bb = bollinger(close, bb_period)
    kc = keltner(high, low, close, kc_period)
    squeeze_on = (bb["upper"] < kc["upper"]) & (bb["lower"] > kc["lower"])
    return {"squeeze_on": squeeze_on, "bb": bb, "kc": kc}


def vwap(high, low, close, volume) -> np.ndarray:
    h = _as_array(high)
    l = _as_array(low)
    c = _as_array(close)
    v = _as_array(volume)
    typical = (h + l + c) / 3.0
    cum_vol = np.cumsum(v)
    cum_pv = np.cumsum(typical * v)
    out = np.divide(cum_pv, cum_vol, out=np.full_like(c, np.nan), where=cum_vol != 0)
    return out


def vwap_bands(high, low, close, volume, num_std: float = 1.0) -> Dict[str, np.ndarray]:
    vw = vwap(high, low, close, volume)
    typical = (_as_array(high) + _as_array(low) + _as_array(close)) / 3.0
    v = _as_array(volume)
    out_std = np.full_like(vw, np.nan)
    cum_vol = 0.0
    cum_var = 0.0
    for i in range(len(vw)):
        cum_vol += v[i]
        if cum_vol <= 0 or np.isnan(vw[i]):
            continue
        # Running variance of typical price around VWAP, volume-weighted.
        cum_var += v[i] * (typical[i] - vw[i]) ** 2
        out_std[i] = np.sqrt(cum_var / cum_vol)
    return {
        "vwap": vw,
        "upper": vw + num_std * out_std,
        "lower": vw - num_std * out_std,
        "std": out_std,
    }


def relative_volume(volume, lookback: int = 20) -> np.ndarray:
    v = _as_array(volume)
    avg = sma(v, lookback)
    return np.divide(v, avg, out=np.full_like(v, np.nan), where=(avg != 0) & ~np.isnan(avg))


def supertrend(high, low, close, period: int = 10, multiplier: float = 3.0) -> Dict[str, np.ndarray]:
    h = _as_array(high)
    l = _as_array(low)
    c = _as_array(close)
    atr_vals = atr(h, l, c, period)
    hl2 = (h + l) / 2.0
    basic_upper = hl2 + multiplier * atr_vals
    basic_lower = hl2 - multiplier * atr_vals
    final_upper = np.copy(basic_upper)
    final_lower = np.copy(basic_lower)
    trend = np.ones_like(c)
    st = np.full_like(c, np.nan)

    for i in range(1, len(c)):
        if np.isnan(atr_vals[i]):
            continue
        prev_upper = final_upper[i - 1] if not np.isnan(final_upper[i - 1]) else basic_upper[i]
        prev_lower = final_lower[i - 1] if not np.isnan(final_lower[i - 1]) else basic_lower[i]
        final_upper[i] = basic_upper[i] if (basic_upper[i] < prev_upper or c[i - 1] > prev_upper) else prev_upper
        final_lower[i] = basic_lower[i] if (basic_lower[i] > prev_lower or c[i - 1] < prev_lower) else prev_lower
        if c[i] > final_upper[i - 1] if not np.isnan(final_upper[i - 1]) else False:
            trend[i] = 1
        elif c[i] < final_lower[i - 1] if not np.isnan(final_lower[i - 1]) else False:
            trend[i] = -1
        else:
            trend[i] = trend[i - 1]
            if trend[i] == 1 and final_lower[i] < final_lower[i - 1]:
                final_lower[i] = final_lower[i - 1]
            if trend[i] == -1 and final_upper[i] > final_upper[i - 1]:
                final_upper[i] = final_upper[i - 1]
        st[i] = final_lower[i] if trend[i] == 1 else final_upper[i]
    return {"supertrend": st, "direction": trend, "atr": atr_vals}


def adx(high, low, close, period: int = 14) -> Dict[str, np.ndarray]:
    h = _as_array(high)
    l = _as_array(low)
    c = _as_array(close)
    n = len(c)
    plus_dm = np.zeros(n)
    minus_dm = np.zeros(n)
    for i in range(1, n):
        up = h[i] - h[i - 1]
        down = l[i - 1] - l[i]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
    tr = true_range(h, l, c)
    atr_s = np.full(n, np.nan)
    plus_s = np.full(n, np.nan)
    minus_s = np.full(n, np.nan)
    if n <= period:
        nan = np.full(n, np.nan)
        return {"adx": nan, "plus_di": nan, "minus_di": nan}
    atr_s[period] = np.sum(tr[1 : period + 1])
    plus_s[period] = np.sum(plus_dm[1 : period + 1])
    minus_s[period] = np.sum(minus_dm[1 : period + 1])
    for i in range(period + 1, n):
        atr_s[i] = atr_s[i - 1] - (atr_s[i - 1] / period) + tr[i]
        plus_s[i] = plus_s[i - 1] - (plus_s[i - 1] / period) + plus_dm[i]
        minus_s[i] = minus_s[i - 1] - (minus_s[i - 1] / period) + minus_dm[i]
    plus_di = 100.0 * np.divide(plus_s, atr_s, out=np.full(n, np.nan), where=atr_s != 0)
    minus_di = 100.0 * np.divide(minus_s, atr_s, out=np.full(n, np.nan), where=atr_s != 0)
    dx = 100.0 * np.divide(
        np.abs(plus_di - minus_di),
        plus_di + minus_di,
        out=np.full(n, np.nan),
        where=(plus_di + minus_di) != 0,
    )
    adx_vals = np.full(n, np.nan)
    start = period * 2
    if n > start:
        adx_vals[start] = np.nanmean(dx[period + 1 : start + 1])
        for i in range(start + 1, n):
            adx_vals[i] = ((adx_vals[i - 1] * (period - 1)) + dx[i]) / period
    return {"adx": adx_vals, "plus_di": plus_di, "minus_di": minus_di}


def last_valid(values) -> Optional[float]:
    arr = _as_array(values)
    for value in arr[::-1]:
        if not np.isnan(value):
            return float(value)
    return None


def ema_stack_bias(close, fast: int = 9, mid: int = 21, slow: int = 50) -> Tuple[str, float]:
    data = _as_array(close)
    e_fast = last_valid(ema(data, fast))
    e_mid = last_valid(ema(data, mid))
    e_slow = last_valid(ema(data, slow))
    price = float(data[-1])
    if None in (e_fast, e_mid, e_slow):
        return "neutral", 0.0
    if price > e_fast > e_mid > e_slow:
        return "bullish", 1.0
    if price < e_fast < e_mid < e_slow:
        return "bearish", -1.0
    if e_fast > e_mid:
        return "bullish", 0.45
    if e_fast < e_mid:
        return "bearish", -0.45
    return "neutral", 0.0
