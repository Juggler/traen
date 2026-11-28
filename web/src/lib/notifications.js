// The mobile push card's client: the /api/notifications calls and the browser
// side of enabling a device. The decisions (which delivery model, is the key
// current, what to say) are in push.js so they can be unit-tested; this file is
// the thin layer that talks to the browser and the server.
import { MalformedResponseError, apiFetch, fetchJson, jsonOrError } from "./api.js";
import { detectEnv, pushSupport, subscriptionMatchesKey, urlBase64ToUint8Array } from "./push.js";

const SW_URL = "/sw.js";
const JSON_HEADERS = { "content-type": "application/json" };

// ── the server ───────────────────────────────────────────────────────────────

export async function loadNotificationSettings() {
  return fetchJson("/api/notifications", { cache: "no-store" });
}

// Kind id → how many writes of its switch have landed (the per-key count the session reports' saves
// keep): a settings read issued before one is older than that switch.
const switchWrites = new Map();

/** The settings as read now, but for a switch written since the read was issued: that one stays as
 *  `onScreen()` shows it, so a read on its way while two switches flip cannot flip one back. */
export async function readNotificationSettings(onScreen = () => null) {
  const seen = new Map(switchWrites);
  const read = await loadNotificationSettings();
  const written = (id) => (switchWrites.get(id) ?? 0) !== (seen.get(id) ?? 0);
  const kept = new Map((onScreen()?.kinds ?? []).filter((kind) => written(kind.id)).map((kind) => [kind.id, kind]));
  return kept.size ? { ...read, kinds: (read.kinds ?? []).map((kind) => kept.get(kind.id) ?? kind) } : read;
}

/** Register (or refresh) this browser's subscription. Idempotent per endpoint on
 *  the server, so a retry after a dropped response cannot create a second device. */
export async function registerDevice(subscription) {
  const json = subscription.toJSON();
  const device = await fetchJson("/api/notifications/subscriptions", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ endpoint: json.endpoint, keys: json.keys, user_agent: navigator.userAgent }),
    retry: true,
  });
  // The device's id is in this answer only; one that could not be read fails, and a re-post is safe.
  if (device.id === undefined) throw new MalformedResponseError(201);
  return device;
}

export async function forgetDevice(id) {
  // 404 = already gone, which is the state we wanted.
  await apiFetch(`/api/notifications/subscriptions/${id}`, { method: "DELETE", retry: true,
    read: (res) => (res.ok || res.status === 404 ? null : jsonOrError(res)) });
}

export async function setNotificationPreferences(changes) {
  const settings = await fetchJson("/api/notifications/preferences", {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(changes),
    retry: true,
  });
  for (const id of Object.keys(changes)) switchWrites.set(id, (switchWrites.get(id) ?? 0) + 1);
  return settings.kinds === undefined ? loadNotificationSettings() : settings; // taken, its answer unread
}

export async function sendTestPush() {
  const outcome = await fetchJson("/api/notifications/test", { method: "POST" });
  // What was delivered is in this answer only.
  if (outcome.delivered === undefined) throw new MalformedResponseError(200);
  return outcome;
}

// ── the browser ──────────────────────────────────────────────────────────────

export function currentSupport() {
  return pushSupport(detectEnv());
}

async function existingPushManager(support) {
  if (support.model === "declarative") return window.pushManager;
  if (support.model === "worker") return (await navigator.serviceWorker.getRegistration())?.pushManager ?? null;
  return null;
}

async function pushManagerForSubscribe(support) {
  if (support.model === "declarative") return window.pushManager;
  if (support.model === "worker") {
    // Registered only when the athlete opts in — the worker handles push and a
    // tap on the notification, nothing else (no fetch handler, no caching).
    const reg = await navigator.serviceWorker.register(SW_URL);
    await navigator.serviceWorker.ready;
    return reg.pushManager;
  }
  return null;
}

/** This browser's live subscription, if any (never registers anything). */
export async function currentSubscription(support = currentSupport()) {
  const pm = await existingPushManager(support);
  return pm ? pm.getSubscription() : null;
}

/**
 * The "enable on this device" tap. On iOS both the permission prompt and the
 * subscribe must run inside the tap's user activation, so this does everything in
 * one call: permission → (re)subscribe under the server's key → register.
 * Returns { permission, device } — device is null when permission was refused.
 */
export async function enablePush(vapidPublicKey, support = currentSupport()) {
  if (!support.model) throw new Error("push notifications are not available here");
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return { permission, device: null };
  const pm = await pushManagerForSubscribe(support);
  let sub = await pm.getSubscription();
  if (sub && !subscriptionMatchesKey(sub, vapidPublicKey)) {
    await sub.unsubscribe().catch(() => {});
    sub = null;
  }
  if (!sub) {
    sub = await pm.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(vapidPublicKey) });
  }
  const device = await registerDevice(sub);
  return { permission, device };
}

/** The "turn off" tap: unsubscribe the browser, forget the row. */
export async function disablePush(deviceId, support = currentSupport()) {
  const sub = await currentSubscription(support);
  if (sub) await sub.unsubscribe().catch(() => {});
  if (deviceId) await forgetDevice(deviceId);
}

/**
 * Re-post the live subscription so the server's record stays current (a browser
 * may rotate the endpoint or keys; last_seen_at tells the card which devices are
 * still around). Called on every signed-in open and by the card on mount.
 * Returns { device } when registered, { stale: true } when the server's key has
 * changed since this device subscribed, or null when there is nothing to sync.
 * Never throws — it is housekeeping.
 */
export async function syncPushSubscription(settings = null) {
  try {
    const support = currentSupport();
    if (!support.model || Notification.permission !== "granted") return null;
    const sub = await currentSubscription(support);
    if (!sub) return null;
    const st = settings ?? (await loadNotificationSettings());
    if (!st.configured) return null;
    if (!subscriptionMatchesKey(sub, st.vapid_public_key)) return { stale: true, device: null };
    return { stale: false, device: await registerDevice(sub) };
  } catch {
    return null;
  }
}
