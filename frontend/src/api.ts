import type { AppNotification, DashboardSnapshot } from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export async function fetchDashboard(): Promise<DashboardSnapshot> {
  const response = await fetch(`${API_BASE}/api/dashboard`);
  if (!response.ok) {
    throw new Error(`Dashboard request failed (${response.status})`);
  }
  return response.json();
}

export async function refreshScan(): Promise<DashboardSnapshot> {
  const response = await fetch(`${API_BASE}/api/scan`, { method: "POST" });
  if (!response.ok) {
    throw new Error(`Refresh failed (${response.status})`);
  }
  return response.json();
}

export async function fetchNotifications(): Promise<{ notifications: AppNotification[]; unread_count: number }> {
  const response = await fetch(`${API_BASE}/api/notifications`);
  if (!response.ok) {
    throw new Error(`Notifications request failed (${response.status})`);
  }
  return response.json();
}

export async function markNotificationRead(id: string): Promise<void> {
  await fetch(`${API_BASE}/api/notifications/${id}/read`, { method: "POST" });
}

export async function markAllNotificationsRead(): Promise<void> {
  await fetch(`${API_BASE}/api/notifications/read-all`, { method: "POST" });
}

export function liveSocketUrl(): string {
  if (import.meta.env.VITE_WS_URL) {
    return import.meta.env.VITE_WS_URL;
  }
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  return `${protocol}://${window.location.host}/ws/live`;
}
