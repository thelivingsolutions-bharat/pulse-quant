import { fmtTime } from "../format";
import type { AppNotification } from "../types";

interface Props {
  open: boolean;
  notifications: AppNotification[];
  unreadCount: number;
  desktopOn: boolean;
  soundOn: boolean;
  desktopHint: string | null;
  selectedId: string | null;
  onClose: () => void;
  onSelect: (note: AppNotification) => void;
  onMarkAll: () => void;
  onToggleDesktop: () => void;
  onToggleSound: () => void;
}

export function NotificationCenter({
  open,
  notifications,
  unreadCount,
  desktopOn,
  soundOn,
  desktopHint,
  selectedId,
  onClose,
  onSelect,
  onMarkAll,
  onToggleDesktop,
  onToggleSound,
}: Props) {
  if (!open) return null;
  const selected = notifications.find((note) => note.id === selectedId) ?? null;
  return (
    <div className="notify-layer">
      <button className="notify-backdrop" aria-label="Close notifications" onClick={onClose} />
      <aside className="notify-panel">
        <header className="panel-head">
          <h2>Notification center</h2>
          <div className="notify-head-actions">
            <span className="muted">{unreadCount} unread</span>
            <button className="notify-close" onClick={onClose}>Close</button>
          </div>
        </header>
        <div className="notify-toggles">
          <button className={desktopOn ? "active" : ""} onClick={onToggleDesktop}>
            Desktop {desktopOn ? "On" : "Off"}
          </button>
          <button className={soundOn ? "active" : ""} onClick={onToggleSound}>
            Sound {soundOn ? "On" : "Off"}
          </button>
          <button onClick={onMarkAll}>Mark all read</button>
        </div>
        {desktopHint ? <p className="muted tiny">{desktopHint}</p> : null}
        {selected ? (
          <article className="notify-inspect">
            <div className="event-top">
              <span className={`cat ${selected.category}`}>{selected.category}</span>
              <span className="muted tiny">{fmtTime(selected.created_at)} IST</span>
            </div>
            <strong>{selected.title}</strong>
            <p>{selected.body}</p>
          </article>
        ) : null}
        <div className="notify-list">
          {notifications.length === 0 ? (
            <div className="empty">No alerts yet. High-conviction signals, regime shifts, events, and trading plans will land here.</div>
          ) : (
            notifications.map((note) => (
              <button
                key={note.id}
                className={`notify-item ${note.read ? "read" : "unread"} ${selectedId === note.id ? "active" : ""}`}
                onClick={() => onSelect(note)}
              >
                <div className="event-top">
                  <span className={`cat ${note.category}`}>{note.category}</span>
                  <span className="muted tiny">{fmtTime(note.created_at)} IST</span>
                </div>
                <strong>{note.title}</strong>
                <p>{note.body}</p>
              </button>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}

export function ToastStack({
  toasts,
  onDismiss,
  onOpen,
}: {
  toasts: AppNotification[];
  onDismiss: (id: string) => void;
  onOpen?: (toast: AppNotification) => void;
}) {
  if (!toasts.length) return null;
  const visible = toasts.slice(0, 1);
  return (
    <div className="toast-stack">
      {visible.map((toast) => (
        <article
          key={toast.id}
          className={`toast ${toast.severity}`}
          onClick={() => onOpen?.(toast)}
        >
          <div>
            <span className={`cat ${toast.category}`}>{toast.category}</span>
            <strong>{toast.title}</strong>
            <p>{toast.body}</p>
          </div>
          <button
            onClick={(event) => {
              event.stopPropagation();
              onDismiss(toast.id);
            }}
          >
            Dismiss
          </button>
        </article>
      ))}
    </div>
  );
}
