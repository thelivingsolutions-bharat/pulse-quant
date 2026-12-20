export type Direction = "LONG" | "SHORT" | "CALL" | "PUT";
export type SignalCategory = "nifty_options" | "sensex_options" | "intraday_stocks" | "crude_oil";
export type MarketRegime = "Trending" | "Choppy" | "Event Caution";
export type DataStatus = "live" | "demo" | "eod";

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

export interface FiiDiiFlowSnapshot {
  as_of: string;
  fii_cash_net: number;
  dii_cash_net: number;
  fii_cash_net_5d: number;
  dii_cash_net_5d: number;
  fii_index_fut_long_ratio: number;
  fii_index_fut_long_ratio_change: number;
  fii_index_fut_net: number;
  fii_stock_fut_net: number;
  fii_index_call_long: number;
  fii_index_call_short: number;
  fii_index_put_long: number;
  fii_index_put_short: number;
  source: string;
}

export interface InstitutionalBias {
  score: number;
  regime: string;
  narrative: string;
  cash_tone: string;
  futures_tone: string;
  options_tone: string;
  reasons: string[];
}

export interface IndexOptionPositioning {
  underlying: string;
  spot: number;
  pcr: number;
  pcr_trend: string;
  max_pain: number;
  call_wall: number;
  put_wall: number;
  iv_skew: number;
  atm_iv: number;
  expected_range_low: number;
  expected_range_high: number;
  aggressive_shift: string;
  summary: string;
}

export interface StockOptionPositioning {
  symbol: string;
  spot: number;
  change_pct: number;
  pcr: number;
  buildup: string;
  unusual_oi: boolean;
  bias: string;
  score: number;
  summary: string;
}

export interface BulkBlockDeal {
  id: string;
  symbol: string;
  deal_type: string;
  side: string;
  quantity: number;
  price: number;
  value_cr: number;
  counterparty: string;
  institution_quality: string;
  vs_close_pct: number;
  vs_vwap_pct: number;
}

export interface DealScore {
  symbol: string;
  net_value_cr: number;
  accumulation: string;
  score: number;
  summary: string;
}

export interface PlanReasoning {
  thesis: string;
  confluence_score: number;
  breakdown: Record<string, number>;
  technical: string[];
  options: string[];
  context: string[];
  execution: Record<string, string | number>;
}

export interface IndexGamePlan {
  instrument: string;
  display_name: string;
  primary_bias: string;
  spot?: number;
  bullish_above: number;
  bearish_below: number;
  support_zones: number[];
  resistance_zones: number[];
  invalidation: number;
  preferred_strategy: string;
  strike_focus: string;
  expected_range_low: number;
  expected_range_high: number;
  call_wall?: number;
  put_wall?: number;
  max_pain?: number;
  pcr?: number;
  catalysts: string[];
  event_risk: boolean;
  rationale: string[];
  reasoning?: PlanReasoning | null;
}

export interface FnoPlan {
  id: string;
  kind: string;
  instrument: string;
  display_name: string;
  direction: string;
  contract: string;
  buildup: string;
  pcr: number;
  iv_note: string;
  trigger: number;
  stop_loss: number;
  target_1: number;
  target_2: number;
  reasoning?: PlanReasoning | null;
}

export interface ConvictionBreakdown {
  option_positioning: number;
  bulk_deals: number;
  sector_leadership: number;
  technical_structure: number;
  fundamentals: number;
  news_catalyst: number;
  total: number;
  reasons: string[];
}

export interface ConvictionStock {
  rank: number;
  symbol: string;
  tier: string;
  bias: string;
  score: number;
  ltp?: number;
  change_pct?: number;
  risk_reward?: number;
  insight?: string;
  entry_trigger: number;
  stop_loss: number;
  target_1: number;
  target_2: number;
  target_3?: number;
  option_setup: string;
  deal_setup: string;
  sector: string;
  technical_setup: string;
  catalyst: string;
  event_risk: boolean;
  breakdown: ConvictionBreakdown;
  rationale: string[];
  reasoning?: PlanReasoning | null;
}

export interface WatchlistStock {
  rank: number;
  symbol: string;
  bias: string;
  score: number;
  trigger_above: number;
  trigger_below: number;
  option_setup: string;
  deal_setup: string;
  catalyst: string;
  rationale: string[];
}

export interface TradingPlan {
  id: string;
  plan_date: string;
  session_label: string;
  generated_at: string;
  data_status: DataStatus;
  session_date?: string;
  institutional_flow: FiiDiiFlowSnapshot;
  institutional_bias: InstitutionalBias;
  index_positioning: IndexOptionPositioning[];
  stock_positioning: StockOptionPositioning[];
  bulk_deals: BulkBlockDeal[];
  deal_scores: DealScore[];
  index_plans: IndexGamePlan[];
  fno_plans?: FnoPlan[];
  watchlist: WatchlistStock[];
  conviction_book: ConvictionStock[];
  bullish_for_tomorrow: ConvictionStock[];
  highly_bullish: ConvictionStock[];
  bullish: ConvictionStock[];
  bearish: ConvictionStock[];
  highly_bearish: ConvictionStock[];
  overnight_catalysts: MarketEvent[];
  headline: string;
}

export interface AppNotification {
  id: string;
  category: string;
  title: string;
  body: string;
  severity: string;
  dedupe_key: string;
  created_at: string;
  read: boolean;
  payload: Record<string, unknown>;
}

export interface DashboardSnapshot {
  generated_at: string;
  data_status: DataStatus;
  data_reason?: string;
  session_date?: string;
  regime: MarketRegime;
  regime_detail: string;
  market_strip: MarketStripItem[];
  breadth: BreadthSnapshot;
  sectors: SectorSnapshot[];
  nifty_options: OptionChainSnapshot;
  sensex_options: OptionChainSnapshot;
  signals: TradeSignal[];
  events: MarketEvent[];
  trading_plan?: TradingPlan | null;
  notifications?: AppNotification[];
  unread_count?: number;
  scanner_meta: Record<string, unknown>;
}
