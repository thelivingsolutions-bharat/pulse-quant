import { memo } from "react";
import { fmt } from "../format";
import type { SignalCategory, TradeSignal } from "../types";

const FILTERS: Array<{ id: SignalCategory | "all"; label: string }> = [
  { id: "all", label: "All" },
  { id: "nifty_options", label: "Nifty Options" },
  { id: "sensex_options", label: "Sensex Options" },
  { id: "intraday_stocks", label: "Intraday Stocks" },
  { id: "crude_oil", label: "Crude Oil" },
];

interface Props {
  signals: TradeSignal[];
  filter: SignalCategory | "all";
  onFilter: (value: SignalCategory | "all") => void;
  total: number;
}

export const SignalsPanel = memo(function SignalsPanel({ signals, filter, onFilter, total }: Props) {
  return (
    <section className="panel span-8">
      <header className="panel-head">
        <h2>High-conviction early-move signals</h2>
        <span className="muted">{signals.length} shown · {total} live</span>
      </header>
      <div className="filters">
        {FILTERS.map((item) => (
          <button key={item.id} className={filter === item.id ? "active" : ""} onClick={() => onFilter(item.id)}>
            {item.label}
          </button>
        ))}
      </div>
      {signals.length === 0 ? (
        <div className="empty">No high-conviction setups on this filter. The engine is waiting for HTF/LTF confluence.</div>
      ) : (
        <div className="signal-list">
          {signals.map((signal) => (
            <article key={signal.id} className="signal">
              <div className="signal-top">
                <div>
                  <strong>
                    {signal.display_name}
                    {signal.strike ? ` ${fmt(signal.strike, 0)} ${signal.option_type}` : ""}
                  </strong>
                  <span className={`dir ${signal.direction.toLowerCase()}`}>{signal.direction}</span>
                </div>
                <div className="score">
                  <span className="label">Confluence</span>
                  <strong className="num">{signal.confluence_score.toFixed(1)}</strong>
                </div>
              </div>
              <div className="signal-meta">
                <span>15m {signal.htf_bias}</span>
                <span>LTF {signal.ltf_trigger.replaceAll("_", " ")}</span>
                <span>R:R {signal.risk_reward.toFixed(2)}</span>
              </div>
              <div className="levels">
                <div><span className="label">Entry</span><strong className="num">{fmt(signal.entry)}</strong></div>
                <div><span className="label">Stop</span><strong className="num down">{fmt(signal.stop_loss)}</strong></div>
                <div><span className="label">T1</span><strong className="num up">{fmt(signal.target_1)}</strong></div>
                <div><span className="label">T2</span><strong className="num up">{fmt(signal.target_2)}</strong></div>
                <div><span className="label">T3</span><strong className="num up">{fmt(signal.target_3)}</strong></div>
              </div>
              <div className="breakdown">
                <span>HTF {signal.breakdown.htf_trend}</span>
                <span>LTF {signal.breakdown.ltf_trigger}</span>
                <span>OI {signal.breakdown.option_chain}</span>
                <span>Breadth {signal.breakdown.sector_breadth}</span>
                <span>Fin {signal.breakdown.financials}</span>
                <span>News {signal.breakdown.news_event}</span>
              </div>
              <ul className="reasons">
                {signal.reasons.slice(0, 5).map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      )}
    </section>
  );
});
