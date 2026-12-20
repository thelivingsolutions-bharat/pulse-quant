"""Nifty breadth, relative strength, and sector rotation."""

from __future__ import annotations

from typing import Dict, List, Sequence

from app.models import BreadthSnapshot, Quote, SectorSnapshot
from app.universe import nifty_weight, parent_sector


def compute_breadth(constituents: Sequence[Quote]) -> BreadthSnapshot:
    advances = sum(1 for q in constituents if q.change_pct > 0.05)
    declines = sum(1 for q in constituents if q.change_pct < -0.05)
    unchanged = len(constituents) - advances - declines
    ratio = advances / declines if declines else float(advances or 1)
    weighted = 0.0
    weight_sum = 0.0
    for quote in constituents:
        weight = nifty_weight(quote.symbol)
        weighted += weight * (1.0 if quote.change_pct > 0 else -1.0 if quote.change_pct < 0 else 0.0)
        weight_sum += weight
    weighted_breadth = weighted / weight_sum if weight_sum else 0.0
    ranked = sorted(constituents, key=lambda q: q.change_pct, reverse=True)
    return BreadthSnapshot(
        advances=advances,
        declines=declines,
        unchanged=unchanged,
        advance_decline_ratio=round(ratio, 2),
        weighted_breadth=round(weighted_breadth, 3),
        leaders=ranked[:5],
        laggards=list(reversed(ranked[-5:])),
        constituents=list(constituents),
    )


def rank_sectors(sectors: Sequence[SectorSnapshot]) -> List[SectorSnapshot]:
    ranked = sorted(sectors, key=lambda s: (s.momentum, s.change_pct), reverse=True)
    out: List[SectorSnapshot] = []
    for idx, sector in enumerate(ranked, start=1):
        out.append(sector.model_copy(update={"rank": idx}))
    return out


def relative_strength(stock_change_pct: float, nifty_change_pct: float, sector_change_pct: float) -> Dict[str, float]:
    vs_nifty = stock_change_pct - nifty_change_pct
    vs_sector = stock_change_pct - sector_change_pct
    composite = 0.6 * vs_nifty + 0.4 * vs_sector
    return {"vs_nifty": vs_nifty, "vs_sector": vs_sector, "composite": composite}


def sector_alignment_score(
    direction: str,
    stock_symbol: str,
    breadth: BreadthSnapshot,
    sectors: Sequence[SectorSnapshot],
    nifty_change_pct: float,
    stock_change_pct: float,
) -> Dict[str, float | List[str]]:
    reasons: List[str] = []
    score = 7.0
    bullish = direction.upper() in {"LONG", "CALL"}
    sector_code = parent_sector(stock_symbol)
    sector = next((s for s in sectors if s.symbol == sector_code), None)
    sector_chg = sector.change_pct if sector else 0.0
    rs = relative_strength(stock_change_pct, nifty_change_pct, sector_chg)

    if bullish:
        if breadth.weighted_breadth > 0.15:
            score += 3
            reasons.append(f"Weighted breadth {breadth.weighted_breadth:+.2f} confirms risk-on tape")
        elif breadth.weighted_breadth < -0.2:
            score -= 3
            reasons.append("Weighted breadth negative — long setups faded")
        if rs["composite"] > 0.25:
            score += 3
            reasons.append(f"Relative strength vs Nifty/sector {rs['composite']:+.2f}%")
        if sector and sector.rank <= 4:
            score += 2
            reasons.append(f"{sector.name} among leading sectors")
    else:
        if breadth.weighted_breadth < -0.15:
            score += 3
            reasons.append(f"Weighted breadth {breadth.weighted_breadth:+.2f} confirms risk-off tape")
        elif breadth.weighted_breadth > 0.2:
            score -= 3
            reasons.append("Weighted breadth positive — short setups faded")
        if rs["composite"] < -0.25:
            score += 3
            reasons.append(f"Relative weakness vs Nifty/sector {rs['composite']:+.2f}%")
        if sector and sector.rank >= max(1, len(sectors) - 3):
            score += 2
            reasons.append(f"{sector.name} among lagging sectors")

    score = max(0.0, min(15.0, score))
    return {"score": score, "reasons": reasons, "rs": rs["composite"]}
