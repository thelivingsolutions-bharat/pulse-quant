import { memo } from "react";
import { fmtTime } from "../format";
import type { MarketEvent } from "../types";

export const NewsRadar = memo(function NewsRadar({ events }: { events: MarketEvent[] }) {
  return (
    <section className="panel span-4">
      <header className="panel-head">
        <h2>News & event radar</h2>
        <span className="muted">Catalysts and gates</span>
      </header>
      <div className="event-list">
        {events.map((event) => (
          <article key={event.id} className={`event ${event.impact}`}>
            <div className="event-top">
              <strong>{event.title}</strong>
              <span className={`impact ${event.impact}`}>{event.impact}</span>
            </div>
            <div className="muted tiny">
              {event.category} · {fmtTime(event.scheduled_at)} IST
              {event.gating ? " · gated" : ""}
            </div>
            <p>{event.summary}</p>
            <div className="chips">
              {event.symbols.map((symbol) => (
                <span key={symbol}>{symbol}</span>
              ))}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
});
