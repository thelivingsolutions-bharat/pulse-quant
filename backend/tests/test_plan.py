from datetime import datetime, timezone

import pytest

from app.alerts.telegram import TelegramAlerter
from app.config import Settings
from app.engine.deals import score_deals
from app.engine.flows import score_institutional_flow
from app.engine.plan import (
    TIER_BULLISH,
    TIER_HIGHLY_BULLISH,
    classify_conviction_tier,
    generate_trading_plan,
    rank_conviction_book,
    score_conviction_stock,
)
from app.engine.positioning import synthesize_stock_positioning
from app.models import Quote
from app.providers.deals import DemoDealDataProvider
from app.providers.demo import DemoMarketDataProvider
from app.providers.flows import DemoFlowDataProvider
from app.universe import NIFTY_50


def _quote(symbol: str, change_pct: float, ltp: float = 1000.0) -> Quote:
    return Quote(
        symbol=symbol,
        name=symbol,
        ltp=ltp,
        open=ltp,
        high=ltp * 1.01,
        low=ltp * 0.99,
        close=ltp,
        prev_close=ltp / (1 + change_pct / 100),
        change=ltp * change_pct / 100,
        change_pct=change_pct,
    )


@pytest.mark.asyncio
async def test_fii_dii_flow_scoring_short_covering_or_hedged():
    flow = await DemoFlowDataProvider().get_flows()
    bias = score_institutional_flow(flow)
    assert 0 <= bias.score <= 100
    assert bias.regime in {
        "Risk-On Accumulation",
        "Short-Covering Setup",
        "Hedged/Range-Bound",
        "Distribution/Caution",
    }
    assert bias.reasons
    assert flow.dii_cash_net > 0
    assert flow.fii_cash_net < 0


@pytest.mark.asyncio
async def test_bulk_deal_scoring_accumulation_vs_distribution():
    deals = await DemoDealDataProvider().get_deals()
    scores = score_deals(deals)
    by_symbol = {row.symbol: row for row in scores}
    assert by_symbol["HDFCBANK"].accumulation == "accumulation"
    assert by_symbol["HDFCBANK"].net_value_cr > 0
    assert by_symbol["INFY"].accumulation == "distribution"
    assert by_symbol["INFY"].net_value_cr < 0


def test_highly_bullish_and_bullish_tier_classification():
    assert (
        classify_conviction_tier(84, "LONG", "accumulation", "bullish", False) == TIER_HIGHLY_BULLISH
    )
    assert classify_conviction_tier(70, "LONG", "accumulation", "bullish", False) == TIER_BULLISH
    assert classify_conviction_tier(70, "LONG", "none", "neutral", False) == TIER_BULLISH
    assert classify_conviction_tier(84, "LONG", "distribution", "bullish", False) != TIER_HIGHLY_BULLISH
    assert classify_conviction_tier(84, "LONG", "accumulation", "bullish", True) != TIER_HIGHLY_BULLISH
    assert classify_conviction_tier(22, "SHORT", "distribution", "bearish", False) == "Highly Bearish"
    assert classify_conviction_tier(36, "SHORT", "none", "bearish", False) == "Bearish"


def test_conviction_ranking_puts_highly_bullish_first():
    quote = _quote("HDFCBANK", 1.4, 1748)
    option_row = synthesize_stock_positioning(quote, 11)
    option_row = option_row.model_copy(update={"bias": "LONG", "buildup": "Long Buildup", "unusual_oi": True, "score": 80})
    strong = score_conviction_stock(
        quote=quote,
        option_row=option_row,
        deal_accumulation="accumulation",
        deal_score=82,
        sector=None,
        htf={"bias": "bullish", "structure": {"event": "BOS", "detail": "Bullish break of structure"}},
        events=[],
        prev_high=1760,
        prev_low=1710,
        prev_close=1730,
    )
    weak_quote = _quote("INFY", -1.2, 1896)
    weak_opt = synthesize_stock_positioning(weak_quote, 3).model_copy(
        update={"bias": "SHORT", "buildup": "Short Buildup", "score": 74}
    )
    weak = score_conviction_stock(
        quote=weak_quote,
        option_row=weak_opt,
        deal_accumulation="distribution",
        deal_score=30,
        sector=None,
        htf={"bias": "bearish", "structure": {"event": "LHLL", "detail": "Lower high / lower low"}},
        events=[],
        prev_high=1920,
        prev_low=1870,
        prev_close=1905,
    )
    ranked = rank_conviction_book([weak, strong])
    assert ranked[0].symbol == "HDFCBANK"
    assert ranked[0].tier in {TIER_HIGHLY_BULLISH, TIER_BULLISH}
    assert ranked[0].entry_trigger > 0
    assert ranked[0].stop_loss < ranked[0].entry_trigger
    assert ranked[0].target_1 > ranked[0].entry_trigger
    assert ranked[0].breakdown.total == ranked[0].score


@pytest.mark.asyncio
async def test_trading_plan_generation_includes_bullish_lists():
    provider = DemoMarketDataProvider()
    symbols = ["NIFTY", "SENSEX", "BANKNIFTY", "INDIAVIX", "CRUDEOIL", *NIFTY_50]
    quotes = await provider.get_quotes(symbols)
    from app.engine.breadth import rank_sectors
    from app.models import SectorSnapshot
    from app.universe import SECTOR_INDICES

    sectors = []
    for code, name in SECTOR_INDICES:
        q = await provider.get_quote(code)
        sectors.append(SectorSnapshot(symbol=code, name=name, ltp=q.ltp, change_pct=q.change_pct, momentum=q.change_pct))
    sectors = rank_sectors(sectors)
    plan = await generate_trading_plan(
        provider=provider,
        flow_provider=DemoFlowDataProvider(),
        deal_provider=DemoDealDataProvider(),
        quotes=quotes,
        sectors=sectors,
        nifty_chain=await provider.get_option_chain("NIFTY"),
        sensex_chain=await provider.get_option_chain("SENSEX"),
    )
    assert plan.index_plans
    assert {row.instrument for row in plan.index_plans} == {"NIFTY", "SENSEX", "BANKNIFTY", "CRUDEOIL"}
    assert all(row.spot > 0 and row.reasoning and row.reasoning.technical for row in plan.index_plans)
    assert plan.fno_plans
    assert {row.instrument for row in plan.fno_plans if row.kind == "index"} == {"NIFTY", "SENSEX", "BANKNIFTY", "CRUDEOIL"}
    assert any(row.kind == "stock" for row in plan.fno_plans)
    assert all(row.reasoning and row.reasoning.execution for row in plan.fno_plans)
    assert plan.institutional_bias.regime
    assert plan.bulk_deals
    assert len(plan.conviction_book) >= 15
    assert all(row.reasoning and row.reasoning.thesis and row.ltp > 0 and row.insight for row in plan.conviction_book)
    assert plan.bullish_for_tomorrow == plan.highly_bullish + plan.bullish
    for row in plan.bullish_for_tomorrow:
        assert row.tier in {TIER_HIGHLY_BULLISH, TIER_BULLISH}
        assert row.entry_trigger > 0
        assert row.stop_loss > 0
        assert row.target_1 > 0
    if plan.highly_bullish and plan.bullish:
        assert plan.conviction_book[0].tier == TIER_HIGHLY_BULLISH


def test_telegram_plan_formatter_includes_bullish_block():
    from app.models import (
        DataStatus,
        FiiDiiFlowSnapshot,
        InstitutionalBias,
        TradingPlan,
        ConvictionBreakdown,
        ConvictionStock,
        IndexGamePlan,
    )

    plan = TradingPlan(
        id="plan-1",
        plan_date="2026-12-21",
        session_label="Pre-Market",
        generated_at=datetime.now(timezone.utc),
        data_status=DataStatus.DEMO,
        institutional_flow=FiiDiiFlowSnapshot(
            as_of=datetime.now(timezone.utc),
            fii_cash_net=-1000,
            dii_cash_net=1400,
            fii_cash_net_5d=-3000,
            dii_cash_net_5d=4200,
            fii_index_fut_long_ratio=0.38,
            fii_index_fut_long_ratio_change=0.03,
            fii_index_fut_net=-12000,
            fii_stock_fut_net=800,
            fii_index_call_long=100,
            fii_index_call_short=200,
            fii_index_put_long=180,
            fii_index_put_short=90,
        ),
        institutional_bias=InstitutionalBias(
            score=54.0,
            regime="Short-Covering Setup",
            narrative="Shorts covering.",
            cash_tone="divergent",
            futures_tone="short_covering",
            options_tone="hedged",
            reasons=["FII covering"],
        ),
        index_plans=[
            IndexGamePlan(
                instrument="NIFTY",
                display_name="Nifty 50",
                primary_bias="Bullish",
                bullish_above=25800,
                bearish_below=25500,
                invalidation=25500,
                preferred_strategy="Buy CE on hold above trigger",
                strike_focus="25800 CE",
                expected_range_low=25520,
                expected_range_high=25940,
            )
        ],
        highly_bullish=[
            ConvictionStock(
                rank=1,
                symbol="HDFCBANK",
                tier="Highly Bullish",
                bias="LONG",
                score=84.2,
                entry_trigger=1760,
                stop_loss=1718,
                target_1=1818,
                target_2=1848,
                option_setup="Long Buildup",
                deal_setup="accumulation",
                sector="Nifty Bank",
                technical_setup="bullish",
                catalyst="Bank leadership",
                breakdown=ConvictionBreakdown(
                    option_positioning=24,
                    bulk_deals=18,
                    sector_leadership=14,
                    technical_structure=20,
                    fundamentals=8,
                    news_catalyst=6,
                    total=84.2,
                ),
                rationale=["F&O Long Buildup"],
            )
        ],
        bullish_for_tomorrow=[],
        headline="Short-Covering Setup",
    )
    plan.bullish_for_tomorrow = plan.highly_bullish
    text = TelegramAlerter(Settings(telegram_bot_token="", telegram_chat_id="")).format_trading_plan(plan)
    assert "Highly Bullish / Bullish for Tomorrow" in text
    assert "HDFCBANK" in text
    assert "Highly Bullish" in text
    assert "Pre-Market" in text
    assert "Nifty 50" in text
