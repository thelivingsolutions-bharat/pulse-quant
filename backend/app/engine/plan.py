"""Next-day / pre-market trading plan generator."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence
from uuid import uuid4

from app.engine.deals import deal_score_for, score_deals
from app.engine.events import demo_events, event_risk_for_symbol
from app.engine.flows import score_institutional_flow
from app.engine.fundamentals import financials_score_for_trade, score_fundamentals
from app.engine.levels import central_pivot_range, previous_day_levels
from app.engine.positioning import analyze_index_positioning, expected_range, rank_stock_positioning
from app.engine.scoring import analyze_htf
from app.models import (
    BulkBlockDeal,
    ConvictionBreakdown,
    ConvictionStock,
    DataStatus,
    FiiDiiFlowSnapshot,
    FnoPlan,
    IndexGamePlan,
    MarketEvent,
    OptionChainSnapshot,
    PlanReasoning,
    Quote,
    SectorSnapshot,
    StockOptionPositioning,
    TradingPlan,
    WatchlistStock,
)
from app.market_hours import session_date_label
from app.providers.deals import DemoDealDataProvider
from app.providers.flows import DemoFlowDataProvider
from app.universe import DISPLAY_NAMES, parent_sector

IST = timezone(timedelta(hours=5, minutes=30))

TIER_HIGHLY_BULLISH = "Highly Bullish"
TIER_BULLISH = "Bullish"
TIER_NEUTRAL = "Neutral"
TIER_BEARISH = "Bearish"
TIER_HIGHLY_BEARISH = "Highly Bearish"


def session_label(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(IST)
    minutes = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return "EOD Next-Day"
    if minutes < 9 * 60 + 15:
        return "Pre-Market"
    if minutes >= 15 * 60 + 30:
        return "EOD Next-Day"
    return "Next-Session Refresh"


def next_plan_date(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(IST)
    day = now.date()
    if now.hour * 60 + now.minute >= 15 * 60 + 30:
        day = day + timedelta(days=1)
    while day.weekday() >= 5:
        day = day + timedelta(days=1)
    return day.isoformat()


def overnight_catalysts(events: Sequence[MarketEvent], now: Optional[datetime] = None) -> List[MarketEvent]:
    now = now or datetime.now(IST)
    horizon = now + timedelta(hours=20)
    rows = [event for event in events if event.scheduled_at >= now - timedelta(hours=6) and event.scheduled_at <= horizon]
    extras = [
        MarketEvent(
            id="gift-nifty",
            title="GIFT Nifty overnight cue",
            category="overnight",
            impact="medium",
            scheduled_at=now.replace(hour=8, minute=45, second=0, microsecond=0) + (timedelta(days=1) if now.hour >= 9 else timedelta()),
            symbols=["NIFTY", "SENSEX"],
            summary="Use GIFT Nifty and US futures to confirm or fade the cash open versus the plan triggers.",
            active=True,
            gating=False,
        ),
        MarketEvent(
            id="us-close",
            title="US cash close / futures handoff",
            category="overnight",
            impact="medium",
            scheduled_at=now.replace(hour=2, minute=30, second=0, microsecond=0) + timedelta(days=1 if now.hour >= 3 else 0),
            symbols=["NIFTY", "SENSEX", "CRUDEOIL"],
            summary="Overnight risk tone from US equities, dollar, and crude feeds the pre-market bias.",
            active=True,
            gating=False,
        ),
    ]
    return extras + rows


def classify_conviction_tier(
    score: float,
    option_bias: str,
    deal_accumulation: str,
    htf_bias: str,
    event_risk: bool,
) -> str:
    bullish_option = option_bias == "LONG"
    bearish_option = option_bias == "SHORT"
    if (
        score >= 78
        and bullish_option
        and htf_bias == "bullish"
        and deal_accumulation != "distribution"
        and not event_risk
    ):
        return TIER_HIGHLY_BULLISH
    if score >= 64 and not bearish_option and htf_bias != "bearish" and deal_accumulation != "distribution":
        return TIER_BULLISH
    if (
        score <= 28
        and bearish_option
        and htf_bias == "bearish"
        and deal_accumulation != "accumulation"
        and not event_risk
    ):
        return TIER_HIGHLY_BEARISH
    if score <= 40 and not bullish_option and htf_bias != "bullish":
        return TIER_BEARISH
    return TIER_NEUTRAL


def _round(value: float) -> float:
    return round(value, 2)


def score_conviction_stock(
    *,
    quote: Quote,
    option_row: StockOptionPositioning,
    deal_accumulation: str,
    deal_score: float,
    sector: Optional[SectorSnapshot],
    htf: Dict[str, object],
    events: Sequence[MarketEvent],
    prev_high: float,
    prev_low: float,
    prev_close: float,
) -> ConvictionStock:
    reasons: List[str] = []

    option_points = 8.0
    if option_row.buildup in {"Long Buildup", "Short Covering"}:
        option_points = 20.0 if option_row.buildup == "Long Buildup" else 17.0
        reasons.append(f"F&O {option_row.buildup}")
    elif option_row.buildup in {"Short Buildup", "Long Unwinding"}:
        option_points = 5.0 if option_row.buildup == "Short Buildup" else 7.0
        reasons.append(f"F&O {option_row.buildup}")
    if option_row.unusual_oi:
        option_points = min(25.0, option_points + 4.0)
        reasons.append("Unusual stock OI shift")
    option_points = min(25.0, option_points)

    deal_points = 8.0
    if deal_accumulation == "accumulation":
        deal_points = min(20.0, 12.0 + deal_score / 12.0)
        reasons.append("Bulk/block accumulation")
    elif deal_accumulation == "distribution":
        deal_points = 4.0
        reasons.append("Bulk/block distribution")
    elif deal_score:
        deal_points = 10.0

    sector_points = 7.0
    sector_name = sector.name if sector else {
        "TELECOM": "Telecom",
        "CONSUMER": "Consumer",
        "CHEMICALS": "Chemicals",
        "INFRA": "Nifty Infra",
    }.get(parent_sector(quote.symbol), parent_sector(quote.symbol))
    if sector and sector.rank <= 4 and quote.change_pct > 0:
        sector_points = 14.0
        reasons.append(f"{sector.name} leading sector")
    elif sector and sector.rank >= 9 and quote.change_pct < 0:
        sector_points = 4.0
        reasons.append(f"{sector.name} lagging sector")
    elif sector:
        sector_points = 9.0

    tech_points = 8.0
    htf_bias = str(htf.get("bias", "neutral"))
    structure = htf.get("structure") or {}
    if htf_bias == "bullish":
        tech_points = 16.0
        reasons.append("15m/30m bullish structure")
        if isinstance(structure, dict) and structure.get("event") in {"BOS", "CHoCH", "HHHL"}:
            tech_points = 20.0
            reasons.append(str(structure.get("detail", "Breakout structure")))
    elif htf_bias == "bearish":
        tech_points = 5.0
        reasons.append("15m/30m bearish structure")
    tech_points = min(20.0, tech_points)

    fin = financials_score_for_trade(quote.symbol, "LONG" if option_row.bias != "SHORT" else "SHORT")
    fund_points = float(fin["score"])
    reasons.append(f"Fundamental composite {fin['composite']}")

    event_pack = event_risk_for_symbol(quote.symbol, events)
    news_points = float(event_pack["score"]) * 2.0
    news_points = max(0.0, min(10.0, news_points))
    catalyst = "; ".join(list(event_pack["reasons"])[:2])  # type: ignore[arg-type]
    event_risk = bool(event_pack["gating"])
    if event_risk:
        reasons.append("Event-risk flag into the next session")
    elif catalyst:
        reasons.append(catalyst)

    total = round(option_points + deal_points + sector_points + tech_points + fund_points + news_points, 1)
    # Bearish tapes invert the interpretation of a high raw score only after tiering uses option/HTF.
    directional_score = total
    if option_row.bias == "SHORT" or htf_bias == "bearish":
        directional_score = round(100.0 - total, 1)

    tier = classify_conviction_tier(
        directional_score if option_row.bias != "SHORT" else total,
        option_row.bias,
        deal_accumulation,
        htf_bias,
        event_risk,
    )
    # Recompute bearish tiers from a dedicated weakness score so ranking stays intuitive.
    if option_row.bias == "SHORT" or (htf_bias == "bearish" and deal_accumulation == "distribution"):
        weakness = 100.0 - total
        if weakness <= 28 or (total <= 42 and option_row.bias == "SHORT" and htf_bias == "bearish" and not event_risk):
            tier = TIER_HIGHLY_BEARISH if total <= 42 and htf_bias == "bearish" else TIER_BEARISH
        elif total <= 52:
            tier = TIER_BEARISH
        else:
            tier = classify_conviction_tier(total, option_row.bias, deal_accumulation, htf_bias, event_risk)

    cpr = central_pivot_range(prev_high, prev_low, prev_close)
    pd = previous_day_levels(prev_high, prev_low, prev_close)
    bullish_tier = tier in {TIER_HIGHLY_BULLISH, TIER_BULLISH}
    if bullish_tier:
        entry = max(quote.ltp, pd["pdh"], cpr["tc"])
        stop = min(pd["pdl"], cpr["bc"], quote.ltp * 0.985)
        t1 = entry + (entry - stop) * 1.4
        t2 = entry + (entry - stop) * 2.1
        t3 = entry + (entry - stop) * 2.8
        bias = "LONG"
    elif tier in {TIER_BEARISH, TIER_HIGHLY_BEARISH}:
        entry = min(quote.ltp, pd["pdl"], cpr["bc"])
        stop = max(pd["pdh"], cpr["tc"], quote.ltp * 1.015)
        t1 = entry - (stop - entry) * 1.4
        t2 = entry - (stop - entry) * 2.1
        t3 = entry - (stop - entry) * 2.8
        bias = "SHORT"
    else:
        entry = quote.ltp
        stop = pd["pdl"]
        t1 = pd["pdh"]
        t2 = cpr["r1"]
        t3 = cpr["r1"] + (cpr["r1"] - cpr["pivot"])
        bias = "NEUTRAL"

    breakdown = ConvictionBreakdown(
        option_positioning=round(option_points, 1),
        bulk_deals=round(deal_points, 1),
        sector_leadership=round(sector_points, 1),
        technical_structure=round(tech_points, 1),
        fundamentals=round(fund_points, 1),
        news_catalyst=round(news_points, 1),
        total=total,
        reasons=reasons[:8],
    )
    return ConvictionStock(
        rank=0,
        symbol=quote.symbol,
        tier=tier,
        bias=bias,
        score=total,
        ltp=_round(quote.ltp),
        change_pct=round(quote.change_pct, 2),
        risk_reward=round(abs(t1 - entry) / abs(entry - stop), 2) if entry != stop else 0.0,
        insight=f"HTF {htf_bias}; {option_row.buildup}; {sector_name}; {catalyst or 'no fresh catalyst'}",
        entry_trigger=_round(entry),
        stop_loss=_round(stop),
        target_1=_round(t1),
        target_2=_round(t2),
        target_3=_round(t3),
        target_zones=[_round(t1), _round(t2), _round(t3)],
        reasoning=PlanReasoning(
            thesis=f"{quote.symbol} {tier}: {bias} bias from F&O, sector, and higher-timeframe structure.",
            confluence_score=total,
            breakdown={
                "option_positioning": round(option_points, 1),
                "bulk_deals": round(deal_points, 1),
                "sector_leadership": round(sector_points, 1),
                "technical_structure": round(tech_points, 1),
                "fundamentals": round(fund_points, 1),
                "news_catalyst": round(news_points, 1),
            },
            technical=[
                f"15m/30m bias {htf_bias}",
                f"ADX {float(htf.get('adx') or 0):.1f}, SuperTrend {'bullish' if float(htf.get('supertrend_dir') or 0) > 0 else 'bearish'}",
                f"CPR pivot {cpr['pivot']:.2f}, TC {cpr['tc']:.2f}, BC {cpr['bc']:.2f}",
                f"PDH {prev_high:.2f} / PDL {prev_low:.2f} / PDC {prev_close:.2f}",
                f"Spot {quote.ltp:.2f}, day change {quote.change_pct:+.2f}%",
                *[str(item) for item in list(htf.get("reasons") or [])[:4]],
            ],
            options=[
                f"Buildup {option_row.buildup}, bias {option_row.bias}",
                f"PCR {option_row.pcr:.2f}",
                option_row.summary,
            ],
            context=[
                f"Sector {sector_name}",
                f"Deals {deal_accumulation or 'none'}",
                f"Fundamentals composite {fin['composite']}",
                catalyst or "No stock-specific catalyst",
                "Event risk into the next session" if event_risk else "No gating event risk",
            ],
            execution={
                "trigger": _round(entry),
                "entry_zone": f"{_round(min(entry, quote.ltp))} – {_round(max(entry, quote.ltp))}",
                "stop_loss": _round(stop),
                "target_1": _round(t1),
                "target_2": _round(t2),
                "target_3": _round(t3),
                "invalidation": _round(stop),
                "risk_reward": round(abs(t1 - entry) / abs(entry - stop), 2) if entry != stop else 0.0,
            },
        ),
        option_setup=option_row.buildup,
        deal_setup=deal_accumulation or "none",
        sector=sector_name,
        technical_setup=htf_bias,
        catalyst=catalyst or "No stock-specific catalyst",
        event_risk=event_risk,
        breakdown=breakdown,
        rationale=reasons[:6],
    )


def rank_conviction_book(rows: Sequence[ConvictionStock]) -> List[ConvictionStock]:
    tier_order = {
        TIER_HIGHLY_BULLISH: 0,
        TIER_BULLISH: 1,
        TIER_NEUTRAL: 2,
        TIER_BEARISH: 3,
        TIER_HIGHLY_BEARISH: 4,
    }
    ranked = sorted(rows, key=lambda row: (tier_order.get(row.tier, 9), -row.score, row.symbol))
    out: List[ConvictionStock] = []
    for idx, row in enumerate(ranked, start=1):
        out.append(row.model_copy(update={"rank": idx}))
    return out


def build_index_plan(
    instrument: str,
    quote: Quote,
    positioning: Optional[object],
    bias_regime: str,
    events: Sequence[MarketEvent],
    prev_high: float,
    prev_low: float,
    prev_close: float,
    atr_proxy: float,
) -> IndexGamePlan:
    cpr = central_pivot_range(prev_high, prev_low, prev_close)
    event_pack = event_risk_for_symbol(instrument, events)
    primary = "Neutral"
    if bias_regime in {"Risk-On Accumulation", "Short-Covering Setup"} and quote.change_pct >= -0.15:
        primary = "Bullish"
    elif bias_regime == "Distribution/Caution" or quote.change_pct < -0.4:
        primary = "Bearish"
    elif quote.change_pct >= 0.6 and quote.ltp >= prev_high:
        primary = "Bullish"
    elif quote.change_pct <= -0.6 and quote.ltp <= prev_low:
        primary = "Bearish"
    bullish_above = max(prev_high, cpr["tc"])
    bearish_below = min(prev_low, cpr["bc"])
    if quote.ltp >= bullish_above:
        bullish_above = max(quote.high, quote.ltp)
        if bullish_above <= quote.ltp:
            bullish_above = quote.ltp * 1.0015
    if quote.ltp <= bearish_below:
        bearish_below = min(quote.low, quote.ltp)
        if bearish_below >= quote.ltp:
            bearish_below = quote.ltp * 0.9985
    support = [round(prev_low, 2), round(cpr["s1"], 2), round(cpr["bc"], 2), round(quote.low, 2)]
    resistance = [round(cpr["tc"], 2), round(prev_high, 2), round(cpr["r1"], 2), round(quote.high, 2)]
    if positioning is not None:
        support.append(round(float(getattr(positioning, "put_wall")), 2))
        resistance.append(round(float(getattr(positioning, "call_wall")), 2))
    support = sorted({level for level in support if level <= quote.ltp})
    resistance = sorted({level for level in resistance if level >= quote.ltp})
    if not support:
        support = [round(quote.ltp * 0.992, 2)]
    if not resistance:
        resistance = [round(quote.ltp * 1.008, 2)]
        low = float(getattr(positioning, "expected_range_low"))
        high = float(getattr(positioning, "expected_range_high"))
        strike_focus = (
            f"CE above {bullish_above:.0f} / PE below {bearish_below:.0f}; "
            f"respect put wall {getattr(positioning, 'put_wall'):.0f} and call wall {getattr(positioning, 'call_wall'):.0f}"
        )
        strategy = "Buy CE on hold above trigger" if primary == "Bullish" else "Buy PE on loss of trigger" if primary == "Bearish" else "Fade walls / defined-risk spreads"
    else:
        low, high = expected_range(quote.ltp, 22.0 if instrument == "CRUDEOIL" else 13.0)
        strike_focus = "Use futures or liquid ATM options around the trigger"
        strategy = "MCX crude momentum with inventory-event respect" if instrument == "CRUDEOIL" else "Index futures with CPR invalidation"
        if instrument == "CRUDEOIL":
            primary = "Bullish" if quote.change_pct > 0.2 else "Bearish" if quote.change_pct < -0.2 else "Neutral"
    invalidation = bearish_below if primary != "Bearish" else bullish_above
    rationale = [
        f"Institutional regime: {bias_regime}",
        f"Spot {quote.ltp:.2f} vs PDH {prev_high:.2f} / PDL {prev_low:.2f}",
        f"CPR TC {cpr['tc']:.2f} / BC {cpr['bc']:.2f}",
    ]
    if positioning is not None:
        rationale.append(str(getattr(positioning, "summary")))
    call_wall = float(getattr(positioning, "call_wall", 0) or 0)
    put_wall = float(getattr(positioning, "put_wall", 0) or 0)
    max_pain = float(getattr(positioning, "max_pain", 0) or 0)
    pcr = float(getattr(positioning, "pcr", 0) or 0)
    risk = abs(quote.ltp - invalidation) or quote.ltp * 0.004
    target = bullish_above + risk if primary != "Bearish" else bearish_below - risk
    return IndexGamePlan(
        instrument=instrument,
        display_name=DISPLAY_NAMES.get(instrument, instrument),
        primary_bias=primary,
        spot=round(quote.ltp, 2),
        bullish_above=round(bullish_above, 2),
        bearish_below=round(bearish_below, 2),
        support_zones=support,
        resistance_zones=resistance,
        invalidation=round(invalidation, 2),
        preferred_strategy=strategy,
        strike_focus=strike_focus,
        expected_range_low=round(low, 2),
        expected_range_high=round(high, 2),
        call_wall=round(call_wall, 2),
        put_wall=round(put_wall, 2),
        max_pain=round(max_pain, 2),
        pcr=round(pcr, 3),
        catalysts=list(event_pack["reasons"])[:3],  # type: ignore[arg-type]
        event_risk=bool(event_pack["gating"]),
        rationale=rationale,
        reasoning=PlanReasoning(
            thesis=f"{DISPLAY_NAMES.get(instrument, instrument)} next-session bias is {primary}.",
            confluence_score=round(50 + quote.change_pct * 8, 1),
            breakdown={"price_structure": round(quote.change_pct, 2), "institutional_regime": 1.0 if primary != "Neutral" else 0.0},
            technical=[
                f"Spot {quote.ltp:.2f}, session OHLC {quote.open:.2f}/{quote.high:.2f}/{quote.low:.2f}/{quote.close:.2f}",
                f"PDH {prev_high:.2f} / PDL {prev_low:.2f} / PDC {prev_close:.2f}",
                f"CPR pivot {cpr['pivot']:.2f}, TC {cpr['tc']:.2f}, BC {cpr['bc']:.2f}",
                f"Bullish above {bullish_above:.2f}, bearish below {bearish_below:.2f}",
            ],
            options=[
                f"PCR {pcr:.2f}, max pain {max_pain:.0f}" if pcr or max_pain else "No index option chain; use futures around the trigger",
                f"Put wall {put_wall:.0f}, call wall {call_wall:.0f}" if call_wall or put_wall else strike_focus,
                str(getattr(positioning, "summary", strike_focus)),
            ],
            context=[
                f"Institutional regime: {bias_regime}",
                *list(event_pack["reasons"])[:3],  # type: ignore[arg-type]
            ],
            execution={
                "trigger": round(bullish_above if primary != "Bearish" else bearish_below, 2),
                "entry_zone": f"{round(bearish_below, 2)} – {round(bullish_above, 2)}",
                "stop_loss": round(invalidation, 2),
                "target_1": round(target, 2),
                "target_2": round(target + (risk if primary != "Bearish" else -risk), 2),
                "target_3": round(target + (2 * risk if primary != "Bearish" else -2 * risk), 2),
                "invalidation": round(invalidation, 2),
                "risk_reward": 1.4,
            },
        ),
    )


def _build_fno_plans(index_plans: Sequence[IndexGamePlan], book: Sequence[ConvictionStock], india_vix: float) -> List[FnoPlan]:
    plans: List[FnoPlan] = []
    vix_note = f"India VIX {india_vix:.2f} — {'elevated premium' if india_vix >= 16 else 'contained premium'}"
    for item in index_plans:
        bullish = item.primary_bias != "Bearish"
        direction = "CE" if bullish else "PE"
        if item.instrument == "CRUDEOIL":
            direction = "LONG" if item.primary_bias != "Bearish" else "SHORT"
        contract = item.strike_focus if item.instrument != "CRUDEOIL" else f"MCX Crude Oil futures {direction}"
        trigger = item.bullish_above if bullish else item.bearish_below
        stop = item.invalidation
        step = 100.0 if item.instrument in {"SENSEX", "BANKNIFTY"} else 50.0
        strike = round((item.spot or trigger) / step) * step
        if item.instrument != "CRUDEOIL":
            contract = f"{item.display_name} {int(strike)} {direction}"
        risk = min(abs(trigger - stop) or item.spot * 0.006, max(item.spot * 0.008, 1))
        t1 = trigger + risk * 1.4 if bullish else trigger - risk * 1.4
        t2 = trigger + risk * 2.1 if bullish else trigger - risk * 2.1
        plans.append(
            FnoPlan(
                id=f"fno-{item.instrument}",
                kind="index",
                instrument=item.instrument,
                display_name=item.display_name,
                direction=direction,
                contract=contract,
                buildup=item.primary_bias,
                pcr=item.pcr,
                iv_note=vix_note,
                trigger=round(trigger, 2),
                stop_loss=round(stop, 2),
                target_1=round(t1, 2),
                target_2=round(t2, 2),
                reasoning=item.reasoning,
            )
        )
    buildup_names = {"Long Buildup", "Short Covering", "Short Buildup", "Long Unwinding"}
    stock_rows = [row for row in book if row.option_setup in buildup_names]
    if len(stock_rows) < 8:
        stock_rows = list(book)
    for row in stock_rows[:12]:
        direction = "LONG" if row.bias != "SHORT" else "SHORT"
        plans.append(
            FnoPlan(
                id=f"fno-{row.symbol}",
                kind="stock",
                instrument=row.symbol,
                display_name=row.symbol,
                direction=direction,
                contract=f"{row.symbol} futures / ATM {'CE' if direction == 'LONG' else 'PE'}",
                buildup=row.option_setup,
                pcr=0.0,
                iv_note=vix_note,
                trigger=row.entry_trigger,
                stop_loss=row.stop_loss,
                target_1=row.target_1,
                target_2=row.target_2,
                reasoning=row.reasoning,
            )
        )
    return plans


async def generate_baseline_plan(
    *,
    quotes: Dict[str, Quote],
    sectors: Sequence[SectorSnapshot],
    data_status: DataStatus = DataStatus.DEMO,
) -> TradingPlan:
    """Quote-only plan so the desk can render before candles and option chains arrive."""

    class _QuoteProvider:
        async def get_previous_day(self, symbol: str) -> Dict[str, float]:
            quote = quotes[symbol]
            return {"high": quote.high, "low": quote.low, "close": quote.prev_close or quote.ltp, "open": quote.open}

        async def get_candles(self, symbol: str, timeframe: str, limit: int = 120):
            return []

        async def get_option_chain(self, underlying: str):
            raise RuntimeError("option chain pending")

    empty_chain = OptionChainSnapshot(
        underlying="NIFTY",
        spot=quotes["NIFTY"].ltp if "NIFTY" in quotes else 0.0,
        expiry="",
        pcr=0.0,
        max_pain=0.0,
        atm_iv=0.0,
        iv_skew=0.0,
        call_wall=0.0,
        put_wall=0.0,
        india_vix=quotes["INDIAVIX"].ltp if "INDIAVIX" in quotes else 0.0,
        vix_regime="pending",
    )
    sensex_chain = empty_chain.model_copy(update={"underlying": "SENSEX", "spot": quotes["SENSEX"].ltp if "SENSEX" in quotes else 0.0})
    return await generate_trading_plan(
        provider=_QuoteProvider(),
        flow_provider=DemoFlowDataProvider(),
        deal_provider=DemoDealDataProvider(),
        quotes=quotes,
        sectors=sectors,
        nifty_chain=empty_chain,
        sensex_chain=sensex_chain,
        data_status=data_status,
    )


async def generate_trading_plan(
    *,
    provider,
    flow_provider,
    deal_provider,
    quotes: Dict[str, Quote],
    sectors: Sequence[SectorSnapshot],
    nifty_chain: OptionChainSnapshot,
    sensex_chain: OptionChainSnapshot,
    events: Optional[Sequence[MarketEvent]] = None,
    data_status: DataStatus = DataStatus.DEMO,
) -> TradingPlan:
    now = datetime.now(IST)
    events = list(events or demo_events(now))
    flow = await flow_provider.get_flows()
    bias = score_institutional_flow(flow)
    deals = await deal_provider.get_deals()
    deal_scores = score_deals(deals)
    nifty_pos = analyze_index_positioning(nifty_chain)
    sensex_pos = analyze_index_positioning(sensex_chain)

    from app.universe import NIFTY_50

    for symbol in [*NIFTY_50, "NIFTY", "SENSEX", "BANKNIFTY", "CRUDEOIL", "INDIAVIX"]:
        if symbol not in quotes:
            try:
                quotes[symbol] = await provider.get_quote(symbol)
            except Exception:
                continue
    stock_quotes = [quotes[s] for s in NIFTY_50 if s in quotes]
    positioning = rank_stock_positioning(stock_quotes)
    pos_map = {row.symbol: row for row in positioning}
    sector_map = {row.symbol: row for row in sectors}

    conviction_rows: List[ConvictionStock] = []
    watchlist: List[WatchlistStock] = []
    candidates = []
    for quote in stock_quotes:
        deal = deal_score_for(quote.symbol, deal_scores)
        option_row = pos_map[quote.symbol]
        interest = option_row.score + (deal.score if deal else 50) + abs(quote.change_pct) * 4
        candidates.append((interest, quote, option_row, deal))
    candidates.sort(key=lambda item: item[0], reverse=True)

    async def score_one(quote, option_row, deal) -> ConvictionStock:
        try:
            prev = await provider.get_previous_day(quote.symbol)
        except Exception:
            prev = {"high": quote.high, "low": quote.low, "close": quote.prev_close or quote.ltp}
        try:
            htf = analyze_htf(
                await provider.get_candles(quote.symbol, "15m", 90),
                await provider.get_candles(quote.symbol, "30m", 80),
            )
        except Exception:
            htf = {"bias": "neutral", "score": 6.0, "reasons": ["HTF candles unavailable"], "adx": 0.0, "supertrend_dir": 0.0}
        sector = sector_map.get(parent_sector(quote.symbol))
        return score_conviction_stock(
            quote=quote,
            option_row=option_row,
            deal_accumulation=deal.accumulation if deal else "none",
            deal_score=deal.score if deal else 50.0,
            sector=sector,
            htf=htf,
            events=events,
            prev_high=prev["high"],
            prev_low=prev["low"],
            prev_close=prev["close"],
        )

    import asyncio

    gate = asyncio.Semaphore(4)

    async def guarded(quote, option_row, deal) -> ConvictionStock:
        async with gate:
            return await score_one(quote, option_row, deal)

    conviction_rows = list(await asyncio.gather(*(guarded(quote, option_row, deal) for _, quote, option_row, deal in candidates)))

    book = rank_conviction_book(conviction_rows)
    highly_bullish = [row for row in book if row.tier == TIER_HIGHLY_BULLISH]
    bullish = [row for row in book if row.tier == TIER_BULLISH]
    bearish = [row for row in book if row.tier == TIER_BEARISH]
    highly_bearish = [row for row in book if row.tier == TIER_HIGHLY_BEARISH]
    bullish_for_tomorrow = highly_bullish + bullish

    for idx, row in enumerate(book[:8], start=1):
        watchlist.append(
            WatchlistStock(
                rank=idx,
                symbol=row.symbol,
                bias=row.bias,
                score=row.score,
                trigger_above=row.entry_trigger if row.bias != "SHORT" else row.stop_loss,
                trigger_below=row.entry_trigger if row.bias == "SHORT" else row.stop_loss,
                support=row.stop_loss if row.bias != "SHORT" else row.target_1,
                resistance=row.target_1 if row.bias != "SHORT" else row.stop_loss,
                option_setup=row.option_setup,
                deal_setup=row.deal_setup,
                catalyst=row.catalyst,
                event_risk=row.event_risk,
                rationale=row.rationale,
            )
        )

    bank_chain = None
    try:
        bank_chain = await provider.get_option_chain("BANKNIFTY")
    except Exception:
        bank_chain = None
    bank_pos = analyze_index_positioning(bank_chain) if bank_chain is not None else None

    index_plans = []
    for symbol, positioning_row in (
        ("NIFTY", nifty_pos),
        ("SENSEX", sensex_pos),
        ("BANKNIFTY", bank_pos),
        ("CRUDEOIL", None),
    ):
        quote = quotes.get(symbol)
        if quote is None:
            continue
        try:
            prev = await provider.get_previous_day(symbol)
        except Exception:
            prev = {"high": quote.high, "low": quote.low, "close": quote.prev_close or quote.ltp}
        index_plans.append(
            build_index_plan(
                symbol,
                quote,
                positioning_row,
                bias.regime,
                events,
                prev["high"],
                prev["low"],
                prev["close"],
                atr_proxy=quote.ltp * 0.008,
            )
        )

    fno_plans = _build_fno_plans(index_plans, book, nifty_chain.india_vix)

    headline = (
        f"{bias.regime}: {len(highly_bullish)} highly bullish / {len(bullish)} bullish names for {next_plan_date(now)}"
    )
    return TradingPlan(
        id=str(uuid4()),
        plan_date=next_plan_date(now),
        session_label=session_label(now),
        generated_at=datetime.now(timezone.utc),
        data_status=data_status,
        session_date=session_date_label(),
        institutional_flow=flow,
        institutional_bias=bias,
        index_positioning=[nifty_pos, sensex_pos],
        stock_positioning=positioning[:12],
        bulk_deals=deals,
        deal_scores=deal_scores,
        index_plans=index_plans,
        fno_plans=fno_plans,
        watchlist=watchlist,
        conviction_book=book,
        bullish_for_tomorrow=bullish_for_tomorrow,
        highly_bullish=highly_bullish,
        bullish=bullish,
        bearish=bearish,
        highly_bearish=highly_bearish,
        overnight_catalysts=overnight_catalysts(events, now),
        headline=headline,
    )
