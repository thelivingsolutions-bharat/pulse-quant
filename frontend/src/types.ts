export type Direction = "LONG" | "SHORT" | "CALL" | "PUT";
export type SignalCategory = "nifty_options" | "sensex_options" | "intraday_stocks" | "crude_oil";
export type MarketRegime = "Trending" | "Choppy" | "Event Caution";
export type DataStatus = "live" | "demo";

export interface Quote {
  symbol: string;
  name: string;
  ltp: number;
  change: number;
  change_pct: number;
}

export interface MarketStripItem {
  symbol: string;
  name: string;
  ltp: number;
  change: number;
  change_pct: number;
}

export interface BreadthSnapshot {
  advances: number;
  declines: number;
  unchanged: number;
  advance_decline_ratio: number;
  weighted_breadth: number;
  leaders: Quote[];
  laggards: Quote[];
}

export interface SectorSnapshot {
  symbol: string;
  name: string;
  ltp: number;
  change_pct: number;
  momentum: number;
  rank: number;
}

export interface OptionStrike {
  strike: number;
  call_oi: number;
  put_oi: number;
  call_oi_change: number;
  put_oi_change: number;
  call_iv: number;
  put_iv: number;
  call_buildup: string;
  put_buildup: string;
}

export interface OptionChainSnapshot {
  underlying: string;
  spot: number;
  expiry: string;
  pcr: number;
  pcr_shift: number;
  max_pain: number;
  atm_iv: number;
  iv_skew: number;
  call_wall: number;
  put_wall: number;
  india_vix: number;
  vix_regime: string;
  summary: string;
  strikes: OptionStrike[];
}

export interface ScoreBreakdown {
  htf_trend: number;
  ltf_trigger: number;
  option_chain: number;
  sector_breadth: number;
  financials: number;
  news_event: number;
  total: number;
  reasons: string[];
}

export interface TradeSignal {
  id: string;
  category: SignalCategory;
  instrument: string;
  display_name: string;
  direction: Direction;
  strike?: number | null;
  option_type?: string | null;
  expiry?: string | null;
  entry: number;
  stop_loss: number;
  target_1: number;
  target_2: number;
  target_3: number;
  risk_reward: number;
  confluence_score: number;
  htf_bias: string;
  ltf_trigger: string;
  breakdown: ScoreBreakdown;
  reasons: string[];
  generated_at: string;
}

export interface MarketEvent {
  id: string;
  title: string;
  category: string;
  impact: string;
  scheduled_at: string;
  symbols: string[];
  summary: string;
  gating: boolean;
}

export interface DashboardSnapshot {
  generated_at: string;
  data_status: DataStatus;
  regime: MarketRegime;
  regime_detail: string;
  market_strip: MarketStripItem[];
  breadth: BreadthSnapshot;
  sectors: SectorSnapshot[];
  nifty_options: OptionChainSnapshot;
  sensex_options: OptionChainSnapshot;
  signals: TradeSignal[];
  events: MarketEvent[];
  scanner_meta: Record<string, unknown>;
}
