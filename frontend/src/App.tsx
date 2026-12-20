import { useEffect, useMemo, useState } from "react";
import { fetchDashboard, liveSocketUrl } from "./api";
import { MarketStrip } from "./components/MarketStrip";
import { BreadthPanel } from "./components/BreadthPanel";
import { OptionChainPanel } from "./components/OptionChainPanel";
import { SignalsPanel } from "./components/SignalsPanel";
import { NewsRadar } from "./components/NewsRadar";
import { fmtTime } from "./format";
import type { DashboardSnapshot, SignalCategory } from "./types";

export default function App() {
  const [data, setData] = useState<DashboardSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<SignalCategory | "all">("all");
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchDashboard()
      .then((snapshot) => {
        if (!cancelled) {
          setData(snapshot);
          setError(null);
        }
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });

    let socket: WebSocket | null = null;
    const connectTimer = window.setTimeout(() => {
      socket = new WebSocket(liveSocketUrl());
      socket.onopen = () => setConnected(true);
      socket.onclose = () => setConnected(false);
      socket.onerror = () => setConnected(false);
      socket.onmessage = (event) => {
        try {
          setData(JSON.parse(event.data) as DashboardSnapshot);
          setError(null);
        } catch {
          setError("Malformed live snapshot");
        }
      };
    }, 50);

    const poll = window.setInterval(() => {
      fetchDashboard()
        .then((snapshot) => {
          setData(snapshot);
          setError(null);
        })
        .catch(() => undefined);
    }, 15000);

    return () => {
      cancelled = true;
      window.clearTimeout(connectTimer);
      socket?.close();
      window.clearInterval(poll);
    };
  }, []);

  const signals = useMemo(() => {
    if (!data) return [];
    if (filter === "all") return data.signals;
    return data.signals.filter((signal) => signal.category === filter);
  }, [data, filter]);

  if (!data) {
    return (
      <div className="boot">
        <div className="boot-mark">PQ</div>
        <h1>Pulse Quant</h1>
        <p>{error ?? "Connecting to the scanning engine…"}</p>
      </div>
    );
  }

  return (
    <div className="desk">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">PQ</span>
          <div>
            <strong>Pulse Quant</strong>
            <small>Indian market desk · Nifty · Sensex · F&O · MCX</small>
          </div>
        </div>
        <div className="top-meta">
          <span className={`status-pill ${data.data_status}`}>{data.data_status === "live" ? "LIVE" : "DEMO"}</span>
          <span className={`status-pill ${connected ? "live" : "demo"}`}>{connected ? "STREAM" : "POLL"}</span>
          <span className="clock">{fmtTime(data.generated_at)} IST</span>
        </div>
      </header>

      <MarketStrip items={data.market_strip} regime={data.regime} detail={data.regime_detail} />

      {error ? <div className="banner">{error}</div> : null}

      <main className="grid">
        <BreadthPanel breadth={data.breadth} sectors={data.sectors} />
        <OptionChainPanel nifty={data.nifty_options} sensex={data.sensex_options} />
        <SignalsPanel signals={signals} filter={filter} onFilter={setFilter} total={data.signals.length} />
        <NewsRadar events={data.events} />
      </main>
    </div>
  );
}
