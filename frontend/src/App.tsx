import { useEffect, useMemo, useRef, useState } from "react";
import { fetchDashboard, fetchNotifications, liveSocketUrl, markAllNotificationsRead, markNotificationRead, refreshScan } from "./api";
import {
  desktopEnabled,
  ensureDesktopPermission,
  playAlertChime,
  setDesktopEnabled,
  setSoundEnabled,
  showDesktopNotification,
  soundEnabled,
} from "./alerts";
import { MarketStrip } from "./components/MarketStrip";
import { BreadthPanel } from "./components/BreadthPanel";
import { OptionChainPanel } from "./components/OptionChainPanel";
import { SignalsPanel } from "./components/SignalsPanel";
import { NewsRadar } from "./components/NewsRadar";
import { TradingPlanView } from "./components/TradingPlanView";
import { NotificationCenter, ToastStack } from "./components/NotificationCenter";
import { fmtTime } from "./format";
import type { AppNotification, DashboardSnapshot, SignalCategory } from "./types";

export default function App() {
  const [data, setData] = useState<DashboardSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<SignalCategory | "all">("all");
  const [connected, setConnected] = useState(false);
  const [view, setView] = useState<"desk" | "plan">("desk");
  const [notes, setNotes] = useState<AppNotification[]>([]);
  const [unread, setUnread] = useState(0);
  const [centerOpen, setCenterOpen] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [toasts, setToasts] = useState<AppNotification[]>([]);
  const [desktopOn, setDesktopOn] = useState(false);
  const [soundOn, setSoundOn] = useState(true);
  const [desktopHint, setDesktopHint] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const seenIds = useRef<Set<string>>(new Set());
  const primed = useRef(false);

  useEffect(() => {
    setDesktopOn(desktopEnabled());
    setSoundOn(soundEnabled());
  }, []);

  useEffect(() => {
    let cancelled = false;
    const ingest = (rows: AppNotification[], unreadCount: number) => {
      setNotes(rows);
      setUnread(unreadCount);
      const fresh = rows.filter((note) => !seenIds.current.has(note.id));
      rows.forEach((note) => seenIds.current.add(note.id));
      if (!primed.current) {
        primed.current = true;
        const planNote = fresh.find((note) => note.category === "plan" && !note.read);
        if (planNote) setToasts([planNote]);
        return;
      }
      const incoming = fresh.filter((note) => !note.read).slice(0, 1);
      if (!incoming.length) return;
      setToasts((current) => [...incoming, ...current].slice(0, 1));
      incoming.forEach((note) => {
        playAlertChime();
        showDesktopNotification(note.title, note.body);
      });
    };

    let socket: WebSocket | null = null;
    let connectTimer = 0;
    let poll = 0;
    const applySnapshot = (snapshot: DashboardSnapshot) => {
      setData((current) => {
        if (
          current &&
          current.generated_at === snapshot.generated_at &&
          current.data_reason === snapshot.data_reason &&
          current.unread_count === snapshot.unread_count
        ) {
          return current;
        }
        return snapshot;
      });
      setError(null);
      if (!snapshot.market_strip.length) startLiveUpdates("hydrating");
      else startLiveUpdates(snapshot.data_status);
    };
    let updateMode = "";
    const startLiveUpdates = (status: string) => {
      if (updateMode === status) return;
      updateMode = status;
      window.clearInterval(poll);
      socket?.close();
      socket = null;
      setConnected(false);
      if (status === "hydrating") {
        poll = window.setInterval(() => {
          fetchDashboard().then(applySnapshot).catch(() => undefined);
        }, 2000);
        return;
      }
      if (status === "eod") {
        poll = window.setInterval(() => {
          fetchDashboard().then(applySnapshot).catch(() => undefined);
        }, 5 * 60 * 1000);
        return;
      }
      connectTimer = window.setTimeout(() => {
        socket = new WebSocket(liveSocketUrl());
        socket.onopen = () => setConnected(true);
        socket.onclose = () => setConnected(false);
        socket.onerror = () => setConnected(false);
        socket.onmessage = (event) => {
          try {
            applySnapshot(JSON.parse(event.data) as DashboardSnapshot);
          } catch {
            setError("Malformed live snapshot");
          }
        };
      }, 50);
      poll = window.setInterval(() => {
        fetchDashboard().then(applySnapshot).catch(() => undefined);
      }, 15000);
    };

    fetchDashboard()
      .then((snapshot) => {
        if (!cancelled) {
          applySnapshot(snapshot);
          startLiveUpdates(snapshot.market_strip.length ? snapshot.data_status : "hydrating");
        }
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });

    const notePoll = window.setInterval(() => {
      fetchNotifications()
        .then((payload) => {
          if (!cancelled) ingest(payload.notifications, payload.unread_count);
        })
        .catch(() => undefined);
    }, 30000);

    fetchNotifications()
      .then((payload) => {
        if (!cancelled) ingest(payload.notifications, payload.unread_count);
      })
      .catch(() => undefined);

    return () => {
      cancelled = true;
      window.clearTimeout(connectTimer);
      socket?.close();
      window.clearInterval(poll);
      window.clearInterval(notePoll);
    };
  }, []);

  useEffect(() => {
    if (!toasts.length) return;
    const timer = window.setTimeout(() => setToasts((rows) => rows.slice(0, -1)), 6000);
    return () => window.clearTimeout(timer);
  }, [toasts]);

  useEffect(() => {
    if (!centerOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setCenterOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [centerOpen]);

  const openNote = async (note: AppNotification) => {
    setSelectedId(note.id);
    if (!note.read) {
      await markNotificationRead(note.id);
      setNotes((rows) => rows.map((row) => (row.id === note.id ? { ...row, read: true } : row)));
      setUnread((count) => Math.max(0, count - 1));
    }
  };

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
        <p>{error ?? "Fetching live Upstox quotes…"}</p>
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
          <div className="filters view-toggle">
            <button className={view === "desk" ? "active" : ""} onClick={() => setView("desk")}>Desk</button>
            <button className={view === "plan" ? "active" : ""} onClick={() => setView("plan")}>Trading Plan</button>
          </div>
          <span className={`status-pill ${data.data_status}`} title={data.data_reason || ""}>
            {data.data_status === "live" ? "LIVE" : data.data_status === "eod" ? "Live (EOD / Market Closed)" : "DEMO"}
          </span>
          {data.data_status === "eod" && data.session_date ? (
            <span className="muted tiny data-reason">EOD · {data.session_date}</span>
          ) : data.data_reason ? (
            <span className="muted tiny data-reason">{data.data_reason}</span>
          ) : null}
          <span className={`status-pill ${connected ? "live" : "demo"}`}>{connected ? "STREAM" : "POLL"}</span>
          <span className="clock">{fmtTime(data.generated_at)} IST</span>
          <button
            className="bell"
            disabled={refreshing}
            onClick={async () => {
              setRefreshing(true);
              try {
                const snapshot = await refreshScan();
                setData(snapshot);
                setError(null);
              } catch (err) {
                setError(err instanceof Error ? err.message : "Refresh failed");
              } finally {
                setRefreshing(false);
              }
            }}
          >
            {refreshing ? "Refreshing" : "Refresh"}
          </button>
          <button className="bell" onClick={() => setCenterOpen(true)} aria-label="Open notifications">
            Bell
            {unread > 0 ? <span className="bell-badge">{unread > 99 ? "99+" : unread}</span> : null}
          </button>
        </div>
      </header>

      <MarketStrip items={data.market_strip} regime={data.regime} detail={data.regime_detail} />

      {error ? <div className="banner">{error}</div> : null}

      {!data.market_strip.length ? (
        <div className="banner">{data.data_reason || "Fetching live Upstox quotes…"}</div>
      ) : null}

      {view === "plan" ? (
        data.trading_plan ? (
          <TradingPlanView plan={data.trading_plan} />
        ) : (
          <div className="empty">{data.data_reason || "Fetching live Upstox quotes…"}</div>
        )
      ) : (
        <main className="grid">
          <BreadthPanel breadth={data.breadth} sectors={data.sectors} />
          <OptionChainPanel nifty={data.nifty_options} sensex={data.sensex_options} />
          <SignalsPanel signals={signals} filter={filter} onFilter={setFilter} total={data.signals.length} />
          <NewsRadar events={data.events} />
        </main>
      )}

      <NotificationCenter
        open={centerOpen}
        notifications={notes}
        unreadCount={unread}
        desktopOn={desktopOn}
        soundOn={soundOn}
        desktopHint={desktopHint}
        selectedId={selectedId}
        onClose={() => setCenterOpen(false)}
        onSelect={openNote}
        onMarkAll={async () => {
          await markAllNotificationsRead();
          setNotes((rows) => rows.map((row) => ({ ...row, read: true })));
          setUnread(0);
        }}
        onToggleDesktop={async () => {
          const next = !desktopOn;
          if (next) {
            const granted = await ensureDesktopPermission();
            setDesktopEnabled(granted);
            setDesktopOn(granted);
            setDesktopHint(granted ? null : "Browser desktop notifications are blocked or unavailable.");
            return;
          }
          setDesktopEnabled(false);
          setDesktopOn(false);
          setDesktopHint(null);
        }}
        onToggleSound={() => {
          const next = !soundOn;
          setSoundEnabled(next);
          setSoundOn(next);
        }}
      />
      <ToastStack
        toasts={toasts}
        onDismiss={(id) => setToasts((rows) => rows.filter((row) => row.id !== id))}
        onOpen={(toast) => {
          if (toast.category === "plan") setView("plan");
          setToasts((rows) => rows.filter((row) => row.id !== toast.id));
        }}
      />
    </div>
  );
}
