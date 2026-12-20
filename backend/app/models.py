from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    CALL = "CALL"
    PUT = "PUT"


class SignalCategory(str, Enum):
    NIFTY_OPTIONS = "nifty_options"
    SENSEX_OPTIONS = "sensex_options"
    INTRADAY_STOCKS = "intraday_stocks"
    CRUDE_OIL = "crude_oil"


class MarketRegime(str, Enum):
    TRENDING = "Trending"
    CHOPPY = "Choppy"
    EVENT_CAUTION = "Event Caution"


class DataStatus(str, Enum):
    LIVE = "live"
    DEMO = "demo"
    EOD = "eod"


class OIBuildup(str, Enum):
    LONG_BUILDUP = "Long Buildup"
    SHORT_BUILDUP = "Short Buildup"
    SHORT_COVERING = "Short Covering"
    LONG_UNWINDING = "Long Unwinding"
    NEUTRAL = "Neutral"


class Candle(BaseModel):
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class Quote(BaseModel):
    symbol: str
    name: str
    ltp: float
    open: float
    high: float
    low: float
    close: float
    prev_close: float
    change: float
    change_pct: float
    volume: float = 0.0
    instrument_key: str = ""


class OptionStrike(BaseModel):
    strike: float
    expiry: str
    call_ltp: float = 0.0
    put_ltp: float = 0.0
    call_oi: float = 0.0
    put_oi: float = 0.0
    call_oi_change: float = 0.0
    put_oi_change: float = 0.0
    call_volume: float = 0.0
    put_volume: float = 0.0
    call_iv: float = 0.0
    put_iv: float = 0.0
    call_delta: float = 0.0
    put_delta: float = 0.0
    call_gamma: float = 0.0
    put_gamma: float = 0.0
    call_theta: float = 0.0
    put_theta: float = 0.0
    call_buildup: OIBuildup = OIBuildup.NEUTRAL
    put_buildup: OIBuildup = OIBuildup.NEUTRAL


class OptionChainSnapshot(BaseModel):
    underlying: str
    spot: float
    expiry: str
    pcr: float
    pcr_shift: float = 0.0
    max_pain: float
    atm_iv: float
    iv_skew: float
    call_wall: float
    put_wall: float
    india_vix: float
    vix_regime: str
    strikes: List[OptionStrike] = Field(default_factory=list)
    summary: str = ""


class SectorSnapshot(BaseModel):
    symbol: str
    name: str
    ltp: float
    change_pct: float
    momentum: float
    rank: int = 0


class BreadthSnapshot(BaseModel):
    advances: int
    declines: int
    unchanged: int
    advance_decline_ratio: float
    weighted_breadth: float
    leaders: List[Quote] = Field(default_factory=list)
    laggards: List[Quote] = Field(default_factory=list)
    constituents: List[Quote] = Field(default_factory=list)


class FundamentalScore(BaseModel):
    symbol: str
    earnings_growth: float
    roe: float
    operating_margin: float
    debt_to_equity: float
    pe: float
    quality_score: float
    valuation_score: float
    composite: float
    notes: str = ""


class MarketEvent(BaseModel):
    id: str
    title: str
    category: str
    impact: str
    scheduled_at: datetime
    symbols: List[str] = Field(default_factory=list)
    summary: str
    active: bool = True
    gating: bool = False


class ScoreBreakdown(BaseModel):
    htf_trend: float
    ltf_trigger: float
    option_chain: float
    sector_breadth: float
    financials: float
    news_event: float
    total: float
    reasons: List[str] = Field(default_factory=list)


class TradeSignal(BaseModel):
    id: str
    category: SignalCategory
    instrument: str
    display_name: str
    direction: Direction
    strike: Optional[float] = None
    option_type: Optional[str] = None
    expiry: Optional[str] = None
    entry: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float
    risk_reward: float
    confluence_score: float
    htf_bias: str
    ltf_trigger: str
    breakdown: ScoreBreakdown
    reasons: List[str] = Field(default_factory=list)
    generated_at: datetime
    status: str = "active"


class MarketStripItem(BaseModel):
    symbol: str
    name: str
    ltp: float
    change: float
    change_pct: float


class FiiDiiFlowSnapshot(BaseModel):
    as_of: datetime
    fii_cash_net: float
    dii_cash_net: float
    fii_cash_net_5d: float
    dii_cash_net_5d: float
    fii_index_fut_long_ratio: float
    fii_index_fut_long_ratio_change: float
    fii_index_fut_net: float
    fii_stock_fut_net: float
    fii_index_call_long: float
    fii_index_call_short: float
    fii_index_put_long: float
    fii_index_put_short: float
    source: str = "demo"


class InstitutionalBias(BaseModel):
    score: float
    regime: str
    narrative: str
    cash_tone: str
    futures_tone: str
    options_tone: str
    reasons: List[str] = Field(default_factory=list)


class IndexOptionPositioning(BaseModel):
    underlying: str
    spot: float
    pcr: float
    pcr_trend: str
    max_pain: float
    call_wall: float
    put_wall: float
    iv_skew: float
    atm_iv: float
    expected_range_low: float
    expected_range_high: float
    call_writing: str
    put_writing: str
    aggressive_shift: str
    summary: str


class StockOptionPositioning(BaseModel):
    symbol: str
    spot: float
    change_pct: float
    pcr: float
    call_oi_change: float
    put_oi_change: float
    buildup: str
    unusual_oi: bool
    bias: str
    score: float
    summary: str


class BulkBlockDeal(BaseModel):
    id: str
    symbol: str
    deal_type: str
    side: str
    quantity: float
    price: float
    value_cr: float
    counterparty: str
    institution_quality: str
    vs_close_pct: float
    vs_vwap_pct: float
    traded_at: datetime


class DealScore(BaseModel):
    symbol: str
    net_value_cr: float
    accumulation: str
    quality_score: float
    score: float
    deals: List[BulkBlockDeal] = Field(default_factory=list)
    summary: str


class PlanReasoning(BaseModel):
    thesis: str = ""
    confluence_score: float = 0.0
    breakdown: Dict[str, float] = Field(default_factory=dict)
    technical: List[str] = Field(default_factory=list)
    options: List[str] = Field(default_factory=list)
    context: List[str] = Field(default_factory=list)
    execution: Dict[str, Any] = Field(default_factory=dict)


class IndexGamePlan(BaseModel):
    instrument: str
    display_name: str
    primary_bias: str
    spot: float = 0.0
    bullish_above: float
    bearish_below: float
    support_zones: List[float] = Field(default_factory=list)
    resistance_zones: List[float] = Field(default_factory=list)
    invalidation: float
    preferred_strategy: str
    strike_focus: str
    expected_range_low: float
    expected_range_high: float
    call_wall: float = 0.0
    put_wall: float = 0.0
    max_pain: float = 0.0
    pcr: float = 0.0
    catalysts: List[str] = Field(default_factory=list)
    event_risk: bool = False
    rationale: List[str] = Field(default_factory=list)
    reasoning: Optional[PlanReasoning] = None


class FnoPlan(BaseModel):
    id: str
    kind: str
    instrument: str
    display_name: str
    direction: str
    contract: str
    buildup: str = ""
    pcr: float = 0.0
    iv_note: str = ""
    trigger: float
    stop_loss: float
    target_1: float
    target_2: float
    reasoning: Optional[PlanReasoning] = None


class WatchlistStock(BaseModel):
    rank: int
    symbol: str
    bias: str
    score: float
    trigger_above: float
    trigger_below: float
    support: float
    resistance: float
    option_setup: str
    deal_setup: str
    catalyst: str
    event_risk: bool = False
    rationale: List[str] = Field(default_factory=list)


class ConvictionBreakdown(BaseModel):
    option_positioning: float
    bulk_deals: float
    sector_leadership: float
    technical_structure: float
    fundamentals: float
    news_catalyst: float
    total: float
    reasons: List[str] = Field(default_factory=list)


class ConvictionStock(BaseModel):
    rank: int
    symbol: str
    tier: str
    bias: str
    score: float
    ltp: float = 0.0
    change_pct: float = 0.0
    risk_reward: float = 0.0
    insight: str = ""
    entry_trigger: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float = 0.0
    target_zones: List[float] = Field(default_factory=list)
    reasoning: Optional[PlanReasoning] = None
    option_setup: str
    deal_setup: str
    sector: str
    technical_setup: str
    catalyst: str
    event_risk: bool = False
    breakdown: ConvictionBreakdown
    rationale: List[str] = Field(default_factory=list)


class TradingPlan(BaseModel):
    id: str
    plan_date: str
    session_label: str
    generated_at: datetime
    data_status: DataStatus
    session_date: str = ""
    institutional_flow: FiiDiiFlowSnapshot
    institutional_bias: InstitutionalBias
    index_positioning: List[IndexOptionPositioning] = Field(default_factory=list)
    stock_positioning: List[StockOptionPositioning] = Field(default_factory=list)
    bulk_deals: List[BulkBlockDeal] = Field(default_factory=list)
    deal_scores: List[DealScore] = Field(default_factory=list)
    index_plans: List[IndexGamePlan] = Field(default_factory=list)
    fno_plans: List[FnoPlan] = Field(default_factory=list)
    watchlist: List[WatchlistStock] = Field(default_factory=list)
    conviction_book: List[ConvictionStock] = Field(default_factory=list)
    bullish_for_tomorrow: List[ConvictionStock] = Field(default_factory=list)
    highly_bullish: List[ConvictionStock] = Field(default_factory=list)
    bullish: List[ConvictionStock] = Field(default_factory=list)
    bearish: List[ConvictionStock] = Field(default_factory=list)
    highly_bearish: List[ConvictionStock] = Field(default_factory=list)
    overnight_catalysts: List[MarketEvent] = Field(default_factory=list)
    headline: str = ""


class AppNotification(BaseModel):
    id: str
    category: str
    title: str
    body: str
    severity: str = "info"
    dedupe_key: str
    created_at: datetime
    read: bool = False
    payload: Dict[str, Any] = Field(default_factory=dict)


class DashboardSnapshot(BaseModel):
    generated_at: datetime
    data_status: DataStatus
    data_reason: str = "Demo simulation data"
    session_date: str = ""
    regime: MarketRegime
    regime_detail: str
    market_strip: List[MarketStripItem]
    breadth: BreadthSnapshot
    sectors: List[SectorSnapshot]
    nifty_options: OptionChainSnapshot
    sensex_options: OptionChainSnapshot
    signals: List[TradeSignal]
    events: List[MarketEvent]
    trading_plan: Optional[TradingPlan] = None
    notifications: List[AppNotification] = Field(default_factory=list)
    unread_count: int = 0
    scanner_meta: Dict[str, Any] = Field(default_factory=dict)
