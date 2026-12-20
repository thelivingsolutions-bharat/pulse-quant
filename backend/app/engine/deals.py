"""Bulk/block deal scoring and confluence with option/technical context."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List

from app.models import BulkBlockDeal, DealScore

QUALITY_WEIGHT = {
    "domestic_mf": 1.0,
    "insurance": 1.05,
    "fii": 0.95,
    "promoter": 0.8,
    "other": 0.55,
}


def score_deals(deals: Iterable[BulkBlockDeal]) -> List[DealScore]:
    grouped: Dict[str, List[BulkBlockDeal]] = defaultdict(list)
    for deal in deals:
        grouped[deal.symbol].append(deal)

    scores: List[DealScore] = []
    for symbol, rows in grouped.items():
        net = 0.0
        quality = 0.0
        for deal in rows:
            signed = deal.value_cr if deal.side.upper() == "BUY" else -deal.value_cr
            weight = QUALITY_WEIGHT.get(deal.institution_quality, 0.55)
            # Buying above VWAP/close is stronger accumulation; selling below is stronger distribution.
            location = 1.0 + max(-0.25, min(0.25, deal.vs_vwap_pct / 2.0))
            if deal.side.upper() == "SELL":
                location = 1.0 + max(-0.25, min(0.25, -deal.vs_vwap_pct / 2.0))
            net += signed
            quality += weight * location * abs(deal.value_cr)
        quality_score = quality / max(sum(abs(d.value_cr) for d in rows), 1.0)
        raw = 50.0 + max(-30.0, min(30.0, net / 8.0)) + (quality_score - 0.8) * 20.0
        score = round(max(0.0, min(100.0, raw)), 1)
        accumulation = "accumulation" if net > 25 else "distribution" if net < -25 else "two_way"
        scores.append(
            DealScore(
                symbol=symbol,
                net_value_cr=round(net, 1),
                accumulation=accumulation,
                quality_score=round(quality_score, 2),
                score=score,
                deals=rows,
                summary=f"{symbol} {accumulation} · net {net:+.1f} Cr · quality {quality_score:.2f}",
            )
        )
    scores.sort(key=lambda row: abs(row.net_value_cr), reverse=True)
    return scores


def deal_score_for(symbol: str, scores: List[DealScore]) -> DealScore | None:
    return next((row for row in scores if row.symbol == symbol), None)
