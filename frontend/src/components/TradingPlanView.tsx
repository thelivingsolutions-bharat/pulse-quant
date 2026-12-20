import { memo, useEffect, useMemo, useState } from "react";
import { fmt, fmtPct, signedClass } from "../format";
import type { ConvictionStock, FnoPlan, IndexGamePlan, PlanReasoning, TradingPlan } from "../types";

const TIER_FILTERS = ["All", "Highly Bullish", "Bullish", "Bearish", "Highly Bearish"] as const;

type DetailState = {
  title: string;
  subtitle: string;
  reasoning: PlanReasoning;
};

function tierClass(tier: string): string {
  if (tier === "Highly Bullish") return "tier highly";
  if (tier === "Bullish") return "tier bull";
  if (tier === "Highly Bearish") return "tier highly-bear";
  if (tier === "Bearish") return "tier bear";
  return "tier";
}

function fallbackReasoning(title: string, lines: string[], execution: Record<string, string | number>): PlanReasoning {
  return {
    thesis: title,
    confluence_score: 0,
    breakdown: {},
    technical: lines,
    options: [],
    context: [],
    execution,
  };
}

function PlanDetailDrawer({ detail, onClose }: { detail: DetailState; onClose: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const execution = detail.reasoning.execution || {};
  return (
    <div className="plan-drawer-backdrop" onClick={onClose}>
      <aside className="plan-drawer" role="dialog" aria-modal="true" aria-label={detail.title} onClick={(event) => event.stopPropagation()}>
        <header className="panel-head">
          <div>
            <h2>{detail.title}</h2>
            <span className="muted">{detail.subtitle}</span>
          </div>
          <button className="bell" onClick={onClose}>Close</button>
        </header>
        <section>
          <h3>Trade thesis and confluence</h3>
          <p className="summary">{detail.reasoning.thesis}</p>
          <p className="muted">Confluence {detail.reasoning.confluence_score.toFixed(1)}</p>
          <div className="breakdown">
            {Object.entries(detail.reasoning.breakdown || {}).map(([key, value]) => (
              <span key={key}>{key.replaceAll("_", " ")} {Number(value).toFixed(1)}</span>
            ))}
          </div>
        </section>
        <section>
          <h3>Technical and price structure</h3>
          <ul className="reasons">{detail.reasoning.technical.map((line) => <li key={line}>{line}</li>)}</ul>
        </section>
        <section>
          <h3>Option chain and F&O positioning</h3>
          <ul className="reasons">{detail.reasoning.options.map((line) => <li key={line}>{line}</li>)}</ul>
        </section>
        <section>
          <h3>Institutional, sector, and catalyst context</h3>
          <ul className="reasons">{detail.reasoning.context.map((line) => <li key={line}>{line}</li>)}</ul>
        </section>
        <section>
          <h3>Execution playbook</h3>
          <div className="kv-grid">
            {Object.entries(execution).map(([key, value]) => (
              <div key={key}>
                <span className="label">{key.replaceAll("_", " ")}</span>
                <strong className="num">{typeof value === "number" ? fmt(value) : String(value)}</strong>
              </div>
            ))}
          </div>
        </section>
      </aside>
    </div>
  );
}

export const TradingPlanView = memo(function TradingPlanView({ plan }: { plan: TradingPlan }) {
  const [tier, setTier] = useState<(typeof TIER_FILTERS)[number]>("All");
  const [detail, setDetail] = useState<DetailState | null>(null);
  const flow = plan.institutional_flow;
  const bias = plan.institutional_bias;
  const fnoPlans = plan.fno_plans || [];

  const rows = useMemo(() => {
    if (tier === "Highly Bullish") return plan.highly_bullish;
    if (tier === "Bullish") return plan.bullish;
    if (tier === "Bearish") return plan.bearish;
    if (tier === "Highly Bearish") return plan.highly_bearish;
    return plan.conviction_book;
  }, [plan, tier]);

  const openIndex = (item: IndexGamePlan) => {
    setDetail({
      title: item.display_name,
      subtitle: `${item.primary_bias} · spot ${fmt(item.spot || 0)}`,
      reasoning: item.reasoning || fallbackReasoning(item.preferred_strategy, item.rationale, {
        trigger: item.bullish_above,
        stop_loss: item.invalidation,
        invalidation: item.invalidation,
      }),
    });
  };

  const openFno = (item: FnoPlan) => {
    setDetail({
      title: `${item.display_name} ${item.direction}`,
      subtitle: item.contract,
      reasoning: item.reasoning || fallbackReasoning(item.contract, [item.buildup, item.iv_note], {
        trigger: item.trigger,
        stop_loss: item.stop_loss,
        target_1: item.target_1,
        target_2: item.target_2,
      }),
    });
  };

  const openStock = (row: ConvictionStock) => {
    setDetail({
      title: `${row.symbol} · ${row.tier}`,
      subtitle: `${row.bias} · score ${row.score.toFixed(1)}`,
      reasoning: row.reasoning || fallbackReasoning(row.rationale.join(" "), row.rationale, {
        trigger: row.entry_trigger,
        stop_loss: row.stop_loss,
        target_1: row.target_1,
        target_2: row.target_2,
        target_3: row.target_3 || row.target_2,
      }),
    });
  };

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
            <span className="label">Ranked stocks</span>
            <strong className="num">{plan.conviction_book.length}</strong>
          </div>
          <div>
            <span className="label">F&O plans</span>
            <strong className="num">{fnoPlans.length}</strong>
          </div>
        </div>
        <p className="summary">{bias.narrative}</p>
      </section>

      <section className="panel span-12">
        <header className="panel-head">
          <h2>Index trading plans</h2>
          <span className="muted">Nifty 50 · Sensex · Bank Nifty · MCX Crude</span>
        </header>
        <div className="plan-index-grid">
          {plan.index_plans.map((item) => (
            <button key={item.instrument} className="chain-card plan-tap" onClick={() => openIndex(item)}>
              <div className="chain-title">
                <h3>{item.display_name}</h3>
                <span className={item.primary_bias === "Bullish" ? "up" : item.primary_bias === "Bearish" ? "down" : "muted"}>{item.primary_bias}</span>
              </div>
              <div className="kv-grid">
                <div><span className="label">Spot / LTP</span><strong className="num">{fmt(item.spot || 0)}</strong></div>
                <div><span className="label">Bullish above</span><strong className="num up">{fmt(item.bullish_above)}</strong></div>
                <div><span className="label">Bearish below</span><strong className="num down">{fmt(item.bearish_below)}</strong></div>
                <div><span className="label">Call wall</span><strong className="num">{item.call_wall ? fmt(item.call_wall, 0) : "—"}</strong></div>
                <div><span className="label">Put wall</span><strong className="num">{item.put_wall ? fmt(item.put_wall, 0) : "—"}</strong></div>
                <div><span className="label">Max pain</span><strong className="num">{item.max_pain ? fmt(item.max_pain, 0) : "—"}</strong></div>
                <div><span className="label">Invalidation</span><strong className="num">{fmt(item.invalidation)}</strong></div>
              </div>
              <p className="summary">{item.preferred_strategy}</p>
              <span className="tap-hint">Tap for reasoning ›</span>
            </button>
          ))}
        </div>
      </section>

      <section className="panel span-12">
        <header className="panel-head">
          <h2>F&O plan</h2>
          <span className="muted">Index options and stock futures setups</span>
        </header>
        <div className="plan-index-grid">
          {fnoPlans.map((item) => (
            <button key={item.id} className="chain-card plan-tap" onClick={() => openFno(item)}>
              <div className="chain-title">
                <h3>{item.display_name}</h3>
                <span className={item.direction === "PE" || item.direction === "SHORT" ? "down" : "up"}>{item.direction}</span>
              </div>
              <p className="summary">{item.contract}</p>
              <div className="kv-grid">
                <div><span className="label">Buildup</span><strong>{item.buildup || "—"}</strong></div>
                <div><span className="label">PCR</span><strong className="num">{item.pcr ? item.pcr.toFixed(2) : "—"}</strong></div>
                <div><span className="label">Trigger</span><strong className="num">{fmt(item.trigger)}</strong></div>
                <div><span className="label">Stop</span><strong className="num down">{fmt(item.stop_loss)}</strong></div>
                <div><span className="label">T1</span><strong className="num up">{fmt(item.target_1)}</strong></div>
                <div><span className="label">T2</span><strong className="num up">{fmt(item.target_2)}</strong></div>
              </div>
              <p className="muted tiny">{item.iv_note}</p>
              <span className="tap-hint">Tap for reasoning ›</span>
            </button>
          ))}
        </div>
      </section>

      <section className="panel span-12">
        <header className="panel-head">
          <h2>Ranked stocks for tomorrow</h2>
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
          <div className="reco-table-wrap">
            <table className="reco-table">
              <thead>
                <tr>
                  <th>Symbol & Tier</th>
                  <th>LTP & % Chg</th>
                  <th>Score</th>
                  <th>Trigger / Entry</th>
                  <th>Stop-Loss</th>
                  <th>Targets (T1 / T2)</th>
                  <th>R:R</th>
                  <th>Insight</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={`${row.symbol}-${row.tier}`} onClick={() => openStock(row)}>
                    <td>
                      <strong>{row.symbol}</strong>
                      <span className={tierClass(row.tier)}>{row.tier}</span>
                    </td>
                    <td className="num">
                      {fmt(row.ltp || 0)}
                      <span className={signedClass(row.change_pct || 0)}> {fmtPct(row.change_pct || 0)}</span>
                    </td>
                    <td className="num">{row.score.toFixed(1)}</td>
                    <td className="num">{fmt(row.entry_trigger)}</td>
                    <td className="num down">{fmt(row.stop_loss)}</td>
                    <td className="num up">{fmt(row.target_1)} / {fmt(row.target_2)}</td>
                    <td className="num">{(row.risk_reward || 0).toFixed(2)}</td>
                    <td>{row.insight || row.rationale[0] || "Tap for reasoning"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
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
          <span className="muted">Walls · PCR · max pain</span>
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
                <div><span className="label">Max pain</span><strong className="num">{fmt(row.max_pain, 0)}</strong></div>
                <div><span className="label">Put wall</span><strong className="num up">{fmt(row.put_wall, 0)}</strong></div>
                <div><span className="label">Call wall</span><strong className="num down">{fmt(row.call_wall, 0)}</strong></div>
              </div>
              <p className="summary">{row.aggressive_shift}</p>
            </div>
          ))}
        </div>
        <h3>Stock F&O positioning</h3>
        <ul className="tape">
          {plan.stock_positioning.slice(0, 8).map((row) => (
            <li key={row.symbol}>
              <span>{row.symbol} · {row.buildup}{row.unusual_oi ? " · unusual" : ""}</span>
              <span className={`num ${signedClass(row.change_pct)}`}>{fmtPct(row.change_pct)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="panel span-12">
        <header className="panel-head">
          <h2>Bulk / block radar</h2>
          <span className="muted">Accumulation vs distribution</span>
        </header>
        <ul className="tape">
          {plan.deal_scores.map((row) => (
            <li key={row.symbol}>
              <span>{row.symbol} · {row.accumulation}</span>
              <span className={`num ${signedClass(row.net_value_cr)}`}>{row.net_value_cr >= 0 ? "+" : ""}{fmt(row.net_value_cr, 1)} Cr</span>
            </li>
          ))}
        </ul>
      </section>

      {detail ? <PlanDetailDrawer detail={detail} onClose={() => setDetail(null)} /> : null}
    </div>
  );
});
