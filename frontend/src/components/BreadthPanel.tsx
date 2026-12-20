import { memo } from "react";
import { fmt, fmtPct, signedClass } from "../format";
import type { BreadthSnapshot, SectorSnapshot } from "../types";

interface Props {
  breadth: BreadthSnapshot;
  sectors: SectorSnapshot[];
}

export const BreadthPanel = memo(function BreadthPanel({ breadth, sectors }: Props) {
  const total = Math.max(1, breadth.advances + breadth.declines + breadth.unchanged);
  return (
    <section className="panel span-5">
      <header className="panel-head">
        <h2>Market movement & breadth</h2>
        <span className="muted">Nifty 50 constituents</span>
      </header>
      <div className="breadth-stats">
        <div>
          <span className="label">Advances</span>
          <strong className="num up">{breadth.advances}</strong>
        </div>
        <div>
          <span className="label">Declines</span>
          <strong className="num down">{breadth.declines}</strong>
        </div>
        <div>
          <span className="label">A/D ratio</span>
          <strong className="num">{breadth.advance_decline_ratio.toFixed(2)}</strong>
        </div>
        <div>
          <span className="label">Weighted breadth</span>
          <strong className={`num ${signedClass(breadth.weighted_breadth)}`}>{breadth.weighted_breadth.toFixed(2)}</strong>
        </div>
      </div>
      <div className="ad-bar">
        <span className="adv" style={{ width: `${(breadth.advances / total) * 100}%` }} />
        <span className="unc" style={{ width: `${(breadth.unchanged / total) * 100}%` }} />
        <span className="dec" style={{ width: `${(breadth.declines / total) * 100}%` }} />
      </div>
      <div className="split">
        <div>
          <h3>Leaders</h3>
          <ul className="tape">
            {breadth.leaders.map((row) => (
              <li key={row.symbol}>
                <span>{row.symbol}</span>
                <span className="num">{fmt(row.ltp)}</span>
                <span className={`num ${signedClass(row.change_pct)}`}>{fmtPct(row.change_pct)}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Laggards</h3>
          <ul className="tape">
            {breadth.laggards.map((row) => (
              <li key={row.symbol}>
                <span>{row.symbol}</span>
                <span className="num">{fmt(row.ltp)}</span>
                <span className={`num ${signedClass(row.change_pct)}`}>{fmtPct(row.change_pct)}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <h3>Sector heatmap</h3>
      <div className="heatmap">
        {sectors.map((sector) => (
          <div key={sector.symbol} className={`heat ${signedClass(sector.change_pct)}`}>
            <span>{sector.name.replace("Nifty ", "")}</span>
            <strong className="num">{fmtPct(sector.change_pct)}</strong>
          </div>
        ))}
      </div>
    </section>
  );
});
