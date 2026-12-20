import { useMemo, useState } from "react";
import { fmt, fmtPct, signedClass } from "../format";
import type { ConvictionStock, TradingPlan } from "../types";

const TIER_FILTERS = ["Highly Bullish", "Bullish", "All Bullish", "Bearish", "Highly Bearish", "All"] as const;

function tierClass(tier: string): string {
  if (tier === "Highly Bullish") return "tier highly";
  if (tier === "Bullish") return "tier bull";
  if (tier === "Highly Bearish") return "tier highly-bear";
  if (tier === "Bearish") return "tier bear";
  return "tier";
}

function ConvictionCard({ row }: { row: ConvictionStock }) {
  return (
    <article className="signal">
      <div className="signal-top">
        <div>
          <strong>{row.symbol}</strong>
          <span className={tierClass(row.tier)}>{row.tier}</span>
        </div>
        <div className="score">
          <span className="label">Conviction</span>
          <strong className="num">{row.score.toFixed(1)}</strong>
        </div>
      </div>
      <div className="signal-meta">
        <span>{row.option_setup}</span>
        <span>{row.deal_setup}</span>
        <span>{row.sector}</span>
        <span>HTF {row.technical_setup}</span>
        {row.event_risk ? <span className="down">event risk</span> : null}
      </div>
      <div className="levels">
        <div><span className="label">Trigger</span><strong className="num">{fmt(row.entry_trigger)}</strong></div>
        <div><span className="label">Stop</span><strong className="num down">{fmt(row.stop_loss)}</strong></div>
        <div><span className="label">T1</span><strong className="num up">{fmt(row.target_1)}</strong></div>
        <div><span className="label">T2</span><strong className="num up">{fmt(row.target_2)}</strong></div>
      </div>
      <div className="breakdown">
        <span>F&O {row.breakdown.option_positioning}</span>
        <span>Deals {row.breakdown.bulk_deals}</span>
        <span>Sector {row.breakdown.sector_leadership}</span>
        <span>Tech {row.breakdown.technical_structure}</span>
        <span>Fin {row.breakdown.fundamentals}</span>
        <span>News {row.breakdown.news_catalyst}</span>
      </div>
      <ul className="reasons">
        {row.rationale.slice(0, 4).map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
    </article>
  );
}

export function TradingPlanView({ plan }: { plan: TradingPlan }) {
  const [tier, setTier] = useState<(typeof TIER_FILTERS)[number]>("All Bullish");
  const flow = plan.institutional_flow;
  const bias = plan.institutional_bias;

  const rows = useMemo(() => {
    if (tier === "Highly Bullish") return plan.highly_bullish;
    if (tier === "Bullish") return plan.bullish;
    if (tier === "All Bullish") return plan.bullish_for_tomorrow;
    if (tier === "Bearish") return plan.bearish;
    if (tier === "Highly Bearish") return plan.highly_bearish;
    return plan.conviction_book;
  }, [plan, tier]);

  return (
    <div className="plan-view">
      <section className="panel span-12 plan-hero">
        <header className="panel-head">
          <h2>Next-day / pre-market trading plan</h2>
          <span className="muted">
            {plan.data_status === "eod" && plan.session_date
              ? `Live (EOD / Market Closed) · EOD · ${plan.session_date}`
              : `${plan.session_label} · ${plan.plan_date}`}
          </span>
        </header>
        <p className="plan-headline">{plan.headline}</p>
        <div className="breadth-stats">
          <div>
            <span className="label">Institutional regime</span>
            <strong>{bias.regime}</strong>
          </div>
          <div>
            <span className="label">Bias score</span>
            <strong className="num">{bias.score.toFixed(1)}</strong>
          </div>
          <div>
            <span className="label">Highly bullish</span>
            <strong className="num up">{plan.highly_bullish.length}</strong>
          </div>
          <div>
            <span className="label">Bullish</span>
            <strong className="num up">{plan.bullish.length}</strong>
          </div>
        </div>
        <p className="summary">{bias.narrative}</p>
      </section>

      <section className="panel span-5">
        <header className="panel-head">
          <h2>FII / DII institutional flow</h2>
          <span className="muted">{flow.source}</span>
        </header>
        <div className="kv-grid">
          <div><span className="label">FII cash</span><strong className={`num ${signedClass(flow.fii_cash_net)}`}>{fmt(flow.fii_cash_net, 0)} Cr</strong></div>
          <div><span className="label">DII cash</span><strong className={`num ${signedClass(flow.dii_cash_net)}`}>{fmt(flow.dii_cash_net, 0)} Cr</strong></div>
          <div><span className="label">FII 5d</span><strong className={`num ${signedClass(flow.fii_cash_net_5d)}`}>{fmt(flow.fii_cash_net_5d, 0)}</strong></div>
          <div><span className="label">DII 5d</span><strong className={`num ${signedClass(flow.dii_cash_net_5d)}`}>{fmt(flow.dii_cash_net_5d, 0)}</strong></div>
          <div><span className="label">Idx fut long ratio</span><strong className="num">{flow.fii_index_fut_long_ratio.toFixed(2)}</strong></div>
          <div><span className="label">Ratio change</span><strong className={`num ${signedClass(flow.fii_index_fut_long_ratio_change)}`}>{flow.fii_index_fut_long_ratio_change >= 0 ? "+" : ""}{flow.fii_index_fut_long_ratio_change.toFixed(3)}</strong></div>
          <div><span className="label">Stock fut net</span><strong className={`num ${signedClass(flow.fii_stock_fut_net)}`}>{fmt(flow.fii_stock_fut_net, 0)}</strong></div>
          <div><span className="label">Call L/S</span><strong className="num">{fmt(flow.fii_index_call_long, 0)} / {fmt(flow.fii_index_call_short, 0)}</strong></div>
          <div><span className="label">Put L/S</span><strong className="num">{fmt(flow.fii_index_put_long, 0)} / {fmt(flow.fii_index_put_short, 0)}</strong></div>
        </div>
        <ul className="reasons">
          {bias.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      </section>

      <section className="panel span-7">
        <header className="panel-head">
          <h2>Index option positioning</h2>
          <span className="muted">Walls · PCR · max pain · expected range</span>
        </header>
        <div className="chain-wrap">
          {plan.index_positioning.map((row) => (
            <div key={row.underlying} className="chain-card">
              <div className="chain-title">
                <h3>{row.underlying}</h3>
                <span className="muted">Spot {fmt(row.spot)}</span>
              </div>
              <div className="kv-grid">
                <div><span className="label">PCR</span><strong className="num">{row.pcr.toFixed(2)}</strong></div>
                <div><span className="label">PCR trend</span><strong>{row.pcr_trend}</strong></div>
                <div><span className="label">Max pain</span><strong className="num">{fmt(row.max_pain, 0)}</strong></div>
                <div><span className="label">Put wall</span><strong className="num up">{fmt(row.put_wall, 0)}</strong></div>
                <div><span className="label">Call wall</span><strong className="num down">{fmt(row.call_wall, 0)}</strong></div>
                <div><span className="label">Range</span><strong className="num">{fmt(row.expected_range_low, 0)}–{fmt(row.expected_range_high, 0)}</strong></div>
              </div>
              <p className="summary">{row.aggressive_shift}</p>
            </div>
          ))}
        </div>
        <h3>Stock F&O positioning</h3>
        <ul className="tape">
          {plan.stock_positioning.slice(0, 6).map((row) => (
            <li key={row.symbol}>
              <span>{row.symbol} · {row.buildup}{row.unusual_oi ? " · unusual" : ""}</span>
              <span className="num">{row.score.toFixed(0)}</span>
              <span className={`num ${signedClass(row.change_pct)}`}>{fmtPct(row.change_pct)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="panel span-12">
        <header className="panel-head">
          <h2>Index game plan</h2>
          <span className="muted">Nifty · Sensex · MCX Crude</span>
        </header>
        <div className="plan-index-grid">
          {plan.index_plans.map((item) => (
            <article key={item.instrument} className="chain-card">
              <div className="chain-title">
                <h3>{item.display_name}</h3>
                <span className={item.primary_bias === "Bullish" ? "up" : item.primary_bias === "Bearish" ? "down" : "muted"}>{item.primary_bias}</span>
              </div>
              <div className="kv-grid">
                <div><span className="label">Bullish above</span><strong className="num up">{fmt(item.bullish_above)}</strong></div>
                <div><span className="label">Bearish below</span><strong className="num down">{fmt(item.bearish_below)}</strong></div>
                <div><span className="label">Invalidation</span><strong className="num">{fmt(item.invalidation)}</strong></div>
              </div>
              <p className="summary">{item.preferred_strategy}</p>
              <p className="summary">{item.strike_focus}</p>
              <div className="muted tiny">Support {item.support_zones.map((z) => fmt(z, 0)).join(" · ")}</div>
              <div className="muted tiny">Resistance {item.resistance_zones.map((z) => fmt(z, 0)).join(" · ")}</div>
            </article>
          ))}
        </div>
      </section>

      <section className="panel span-8">
        <header className="panel-head">
          <h2>Highly Bullish / Bullish for tomorrow</h2>
          <span className="muted">{rows.length} {rows.length === 1 ? "name" : "names"}</span>
        </header>
        <div className="filters">
          {TIER_FILTERS.map((item) => (
            <button key={item} className={tier === item ? "active" : ""} onClick={() => setTier(item)}>
              {item}
            </button>
          ))}
        </div>
        {rows.length === 0 ? (
          <div className="empty">No names in this conviction tier for the next session.</div>
        ) : (
          <div className="signal-list">
            {rows.map((row) => (
              <ConvictionCard key={`${row.symbol}-${row.tier}`} row={row} />
            ))}
          </div>
        )}
      </section>

      <section className="panel span-4">
        <header className="panel-head">
          <h2>Bulk / block radar</h2>
          <span className="muted">Accumulation vs distribution</span>
        </header>
        <ul className="tape">
          {plan.deal_scores.map((row) => (
            <li key={row.symbol}>
              <span>{row.symbol} · {row.accumulation}</span>
              <span className={`num ${signedClass(row.net_value_cr)}`}>{row.net_value_cr >= 0 ? "+" : ""}{fmt(row.net_value_cr, 1)} Cr</span>
              <span className="num">{row.score.toFixed(0)}</span>
            </li>
          ))}
        </ul>
        <h3>Prints</h3>
        <ul className="tape">
          {plan.bulk_deals.slice(0, 6).map((deal) => (
            <li key={deal.id}>
              <span>{deal.symbol} {deal.side} · {deal.counterparty}</span>
              <span className="num">{fmt(deal.price)}</span>
              <span className="muted">{deal.deal_type}</span>
            </li>
          ))}
        </ul>
        <h3>Overnight catalysts</h3>
        <div className="event-list">
          {plan.overnight_catalysts.slice(0, 5).map((event) => (
            <article key={event.id} className={`event ${event.impact}`}>
              <div className="event-top">
                <strong>{event.title}</strong>
                <span className={`impact ${event.impact}`}>{event.impact}</span>
              </div>
              <p>{event.summary}</p>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
