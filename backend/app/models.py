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


class DashboardSnapshot(BaseModel):
    generated_at: datetime
    data_status: DataStatus
    regime: MarketRegime
    regime_detail: str
    market_strip: List[MarketStripItem]
    breadth: BreadthSnapshot
    sectors: List[SectorSnapshot]
    nifty_options: OptionChainSnapshot
    sensex_options: OptionChainSnapshot
    signals: List[TradeSignal]
    events: List[MarketEvent]
    scanner_meta: Dict[str, Any] = Field(default_factory=dict)
