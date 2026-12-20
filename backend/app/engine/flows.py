"""Institutional FII/DII bias scoring and regime narrative."""

from __future__ import annotations

from app.models import FiiDiiFlowSnapshot, InstitutionalBias


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def score_institutional_flow(flow: FiiDiiFlowSnapshot) -> InstitutionalBias:
    score = 50.0
    reasons = []

    score += _clamp(flow.fii_cash_net / 250.0, -14.0, 14.0)
    score += _clamp(flow.dii_cash_net / 300.0, -10.0, 10.0)
    if flow.fii_cash_net < 0:
        reasons.append(f"FII cash net {flow.fii_cash_net:.0f} Cr — foreign selling")
    else:
        reasons.append(f"FII cash net {flow.fii_cash_net:.0f} Cr — foreign buying")
    if flow.dii_cash_net > 0:
        reasons.append(f"DII cash net {flow.dii_cash_net:.0f} Cr — domestic absorption")
    else:
        reasons.append(f"DII cash net {flow.dii_cash_net:.0f} Cr — domestic distribution")

    score += (flow.fii_index_fut_long_ratio - 0.5) * 36.0
    score += flow.fii_index_fut_long_ratio_change * 90.0
    score += _clamp(flow.fii_stock_fut_net / 400.0, -8.0, 8.0)
    if flow.fii_index_fut_long_ratio < 0.42:
        reasons.append(f"FII index futures long ratio {flow.fii_index_fut_long_ratio:.2f} — still net short")
    else:
        reasons.append(f"FII index futures long ratio {flow.fii_index_fut_long_ratio:.2f}")
    if flow.fii_index_fut_long_ratio_change > 0.02:
        reasons.append("FII index futures shorts covering versus prior session")
    elif flow.fii_index_fut_long_ratio_change < -0.02:
        reasons.append("FII index futures adding shorts")

    call_net = flow.fii_index_call_long - flow.fii_index_call_short
    put_net = flow.fii_index_put_long - flow.fii_index_put_short
    score += _clamp((call_net - put_net) / 25000.0, -10.0, 10.0)
    if put_net > 0 and call_net < 0:
        reasons.append("FII index options: put longs vs call shorts — hedged/defensive book")
        options_tone = "hedged"
    elif call_net > 0 and put_net <= 0:
        reasons.append("FII index options: call longs dominating — upside participation")
        options_tone = "upside"
    else:
        reasons.append("FII index options positioning mixed")
        options_tone = "mixed"

    score = round(_clamp(score, 0.0, 100.0), 1)
    cash_tone = "divergent" if flow.fii_cash_net * flow.dii_cash_net < 0 else ("inflow" if flow.fii_cash_net + flow.dii_cash_net > 0 else "outflow")
    futures_tone = "short_covering" if flow.fii_index_fut_long_ratio_change > 0.02 else (
        "net_short" if flow.fii_index_fut_long_ratio < 0.45 else "net_long"
    )

    if score >= 64 and flow.fii_cash_net > 0 and flow.dii_cash_net >= 0:
        regime = "Risk-On Accumulation"
        narrative = "Foreign and domestic cash buying with supportive futures. Prefer buy-on-dip index and leadership longs."
    elif flow.fii_index_fut_long_ratio_change > 0.02 and flow.fii_index_fut_long_ratio < 0.45 and score >= 48:
        regime = "Short-Covering Setup"
        narrative = "FII cash still heavy, but index futures shorts are covering. Upside can extend if put walls hold."
    elif 44 <= score <= 58 or cash_tone == "divergent":
        regime = "Hedged/Range-Bound"
        narrative = "DII absorption versus FII selling keeps the tape two-way. Trade walls and fade failed breaks."
    else:
        regime = "Distribution/Caution"
        narrative = "Institutional selling and defensive option hedges. Reduce size and wait for invalidation breaks."

    return InstitutionalBias(
        score=score,
        regime=regime,
        narrative=narrative,
        cash_tone=cash_tone,
        futures_tone=futures_tone,
        options_tone=options_tone,
        reasons=reasons,
    )
