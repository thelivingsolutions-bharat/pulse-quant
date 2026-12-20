import { memo } from "react";
import { fmt } from "../format";
import type { OptionChainSnapshot } from "../types";

function ChainCard({ chain }: { chain: OptionChainSnapshot }) {
  const nearby = [...chain.strikes].sort((a, b) => Math.abs(a.strike - chain.spot) - Math.abs(b.strike - chain.spot)).slice(0, 7);
  nearby.sort((a, b) => a.strike - b.strike);
  return (
    <div className="chain-card">
      <div className="chain-title">
        <h3>{chain.underlying}</h3>
        <span className="muted">
          Spot {fmt(chain.spot)} · Exp {chain.expiry}
        </span>
      </div>
      <div className="kv-grid">
        <div>
          <span className="label">PCR</span>
          <strong className="num">{chain.pcr.toFixed(2)}</strong>
        </div>
        <div>
          <span className="label">PCR shift</span>
          <strong className="num">{chain.pcr_shift >= 0 ? "+" : ""}{chain.pcr_shift.toFixed(2)}</strong>
        </div>
        <div>
          <span className="label">Max pain</span>
          <strong className="num">{fmt(chain.max_pain, 0)}</strong>
        </div>
        <div>
          <span className="label">ATM IV</span>
          <strong className="num">{chain.atm_iv.toFixed(1)}</strong>
        </div>
        <div>
          <span className="label">Call wall</span>
          <strong className="num down">{fmt(chain.call_wall, 0)}</strong>
        </div>
        <div>
          <span className="label">Put wall</span>
          <strong className="num up">{fmt(chain.put_wall, 0)}</strong>
        </div>
      </div>
      <p className="summary">{chain.summary}</p>
      <table>
        <thead>
          <tr>
            <th>Call OI</th>
            <th>ΔOI</th>
            <th>Strike</th>
            <th>ΔOI</th>
            <th>Put OI</th>
          </tr>
        </thead>
        <tbody>
          {nearby.map((row) => (
            <tr key={row.strike} className={Math.abs(row.strike - chain.spot) < 30 ? "atm" : ""}>
              <td className="num">{fmt(row.call_oi, 0)}</td>
              <td className="num">{fmt(row.call_oi_change, 0)}</td>
              <td className="num strike">{fmt(row.strike, 0)}</td>
              <td className="num">{fmt(row.put_oi_change, 0)}</td>
              <td className="num">{fmt(row.put_oi, 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="buildup">
        {nearby.slice(2, 5).map((row) => (
          <span key={`${row.strike}-b`}>
            {fmt(row.strike, 0)} · C {row.call_buildup} · P {row.put_buildup}
          </span>
        ))}
      </div>
      <div className="muted tiny">IV skew {chain.iv_skew.toFixed(2)} · VIX regime {chain.vix_regime}</div>
    </div>
  );
}

export const OptionChainPanel = memo(function OptionChainPanel({ nifty, sensex }: { nifty: OptionChainSnapshot; sensex: OptionChainSnapshot }) {
  return (
    <section className="panel span-7">
      <header className="panel-head">
        <h2>Option chain key levels</h2>
        <span className="muted">OI walls · PCR · Max Pain · IV</span>
      </header>
      <div className="chain-wrap">
        <ChainCard chain={nifty} />
        <ChainCard chain={sensex} />
      </div>
    </section>
  );
});
