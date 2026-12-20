import { memo } from "react";
import { fmt, fmtPct, signedClass } from "../format";
import type { MarketRegime, MarketStripItem } from "../types";

interface Props {
  items: MarketStripItem[];
  regime: MarketRegime;
  detail: string;
}

export const MarketStrip = memo(function MarketStrip({ items, regime, detail }: Props) {
  return (
    <section className="strip">
      {items.map((item) => (
        <article key={item.symbol} className="strip-item">
          <span className="label">{item.name}</span>
          <strong className="num">{fmt(item.ltp, item.symbol === "INDIAVIX" ? 2 : 2)}</strong>
          <span className={`chg num ${signedClass(item.change_pct)}`}>
            {item.change > 0 ? "+" : ""}
            {fmt(item.change)} · {fmtPct(item.change_pct)}
          </span>
        </article>
      ))}
      <article className={`strip-item regime ${regime.replace(" ", "-").toLowerCase()}`}>
        <span className="label">Market regime</span>
        <strong>{regime}</strong>
        <span className="muted">{detail}</span>
      </article>
    </section>
  );
});
