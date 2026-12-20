const DESKTOP_KEY = "pq.desktopNotifications";
const SOUND_KEY = "pq.alertSound";

export function desktopEnabled(): boolean {
  return localStorage.getItem(DESKTOP_KEY) === "on";
}

export function soundEnabled(): boolean {
  return localStorage.getItem(SOUND_KEY) !== "off";
}

export function setDesktopEnabled(on: boolean): void {
  localStorage.setItem(DESKTOP_KEY, on ? "on" : "off");
}

export function setSoundEnabled(on: boolean): void {
  localStorage.setItem(SOUND_KEY, on ? "on" : "off");
}

export async function ensureDesktopPermission(): Promise<boolean> {
  if (!("Notification" in window)) return false;
  if (Notification.permission === "granted") return true;
  if (Notification.permission === "denied") return false;
  const result = await Notification.requestPermission();
  return result === "granted";
}

export function showDesktopNotification(title: string, body: string): void {
  if (!desktopEnabled() || !("Notification" in window) || Notification.permission !== "granted") return;
  new Notification(title, { body, silent: true });
}

export function playAlertChime(): void {
  if (!soundEnabled()) return;
  const AudioCtx = window.AudioContext || (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return;
  const ctx = new AudioCtx();
  const now = ctx.currentTime;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = "sine";
  osc.frequency.setValueAtTime(880, now);
  osc.frequency.exponentialRampToValueAtTime(1320, now + 0.12);
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.exponentialRampToValueAtTime(0.08, now + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.28);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(now);
  osc.stop(now + 0.3);
  osc.onended = () => ctx.close();
}
