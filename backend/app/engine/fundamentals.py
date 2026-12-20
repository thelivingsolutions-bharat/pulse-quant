"""Fundamental quality and valuation scoring for the equity universe."""

from __future__ import annotations

from typing import Dict

from app.models import FundamentalScore

# Demo/offline fundamental snapshot. Live mode can overwrite from persistence.
FUNDAMENTAL_BOOK: Dict[str, Dict[str, float]] = {
    "RELIANCE": {"eg": 12.4, "roe": 9.8, "om": 17.2, "de": 0.42, "pe": 24.1},
    "TCS": {"eg": 8.1, "roe": 46.2, "om": 24.8, "de": 0.08, "pe": 28.4},
    "HDFCBANK": {"eg": 14.2, "roe": 16.8, "om": 38.0, "de": 0.0, "pe": 19.6},
    "INFY": {"eg": 6.4, "roe": 31.5, "om": 21.1, "de": 0.09, "pe": 26.8},
    "ICICIBANK": {"eg": 16.8, "roe": 17.4, "om": 36.5, "de": 0.0, "pe": 18.2},
    "HINDUNILVR": {"eg": 4.2, "roe": 20.1, "om": 23.4, "de": 0.02, "pe": 54.0},
    "ITC": {"eg": 7.6, "roe": 28.4, "om": 36.8, "de": 0.01, "pe": 27.2},
    "SBIN": {"eg": 18.5, "roe": 16.1, "om": 32.0, "de": 0.0, "pe": 10.4},
    "BHARTIARTL": {"eg": 22.0, "roe": 18.6, "om": 52.1, "de": 1.35, "pe": 68.0},
    "KOTAKBANK": {"eg": 11.0, "roe": 14.2, "om": 34.0, "de": 0.0, "pe": 20.8},
    "LT": {"eg": 15.2, "roe": 14.8, "om": 11.4, "de": 1.12, "pe": 34.5},
    "AXISBANK": {"eg": 13.4, "roe": 16.0, "om": 33.2, "de": 0.0, "pe": 13.8},
    "SUNPHARMA": {"eg": 10.6, "roe": 16.4, "om": 26.8, "de": 0.12, "pe": 36.2},
    "BAJFINANCE": {"eg": 21.4, "roe": 21.8, "om": 62.0, "de": 3.4, "pe": 32.1},
    "MARUTI": {"eg": 18.0, "roe": 16.9, "om": 12.6, "de": 0.02, "pe": 28.8},
    "TITAN": {"eg": 19.2, "roe": 31.0, "om": 10.8, "de": 0.55, "pe": 82.0},
    "NTPC": {"eg": 9.4, "roe": 12.8, "om": 28.4, "de": 1.28, "pe": 16.4},
    "TATAMOTORS": {"eg": 24.6, "roe": 22.4, "om": 13.1, "de": 0.68, "pe": 11.2},
    "M&M": {"eg": 17.8, "roe": 18.2, "om": 14.4, "de": 0.74, "pe": 27.6},
    "ULTRACEMCO": {"eg": 11.2, "roe": 12.1, "om": 18.6, "de": 0.22, "pe": 42.0},
}


def _clip(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def score_fundamentals(symbol: str, book: Dict[str, Dict[str, float]] | None = None) -> FundamentalScore:
    source = (book or FUNDAMENTAL_BOOK).get(
        symbol,
        {"eg": 8.0, "roe": 14.0, "om": 16.0, "de": 0.6, "pe": 28.0},
    )
    eg = source["eg"]
    roe = source["roe"]
    om = source["om"]
    de = source["de"]
    pe = source["pe"]

    quality = _clip(0.35 * min(roe, 40) * 2.2 + 0.35 * min(om, 40) * 2.0 + 0.30 * max(0.0, 30 - de * 12))
    valuation = _clip(100 - max(0.0, pe - 12) * 1.8)
    growth = _clip(50 + eg * 2.0)
    composite = round(0.4 * quality + 0.3 * valuation + 0.3 * growth, 1)
    notes = "Quality compounder" if composite >= 70 else "Average quality" if composite >= 55 else "Weak quality / rich valuation"
    return FundamentalScore(
        symbol=symbol,
        earnings_growth=eg,
        roe=roe,
        operating_margin=om,
        debt_to_equity=de,
        pe=pe,
        quality_score=round(quality, 1),
        valuation_score=round(valuation, 1),
        composite=composite,
        notes=notes,
    )


def financials_score_for_trade(symbol: str, direction: str) -> Dict[str, float | str]:
    fund = score_fundamentals(symbol)
    score = 5.0
    if fund.composite >= 70:
        score = 9.0
    elif fund.composite >= 58:
        score = 7.0
    elif fund.composite < 48:
        score = 3.0
    if direction.upper() in {"SHORT", "PUT"} and fund.composite < 50:
        score = min(10.0, score + 1.5)
    return {"score": score, "composite": fund.composite, "notes": fund.notes}
