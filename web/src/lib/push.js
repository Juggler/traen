// Pure helpers behind the mobile push card — the support decision, the key
// conversions and the device labels. Nothing here touches the DOM beyond what is
// passed in, so every branch is unit-tested (push.test.js); the browser calls
// live in notifications.js.
//
// Two delivery models, one payload (see traen/integrations/webpush.py):
//   declarative — Safari / iOS 18.4+ Home Screen web apps expose window.pushManager
//                 and display the server's JSON themselves. No service worker.
//   worker      — everything else (Chrome, Firefox, Edge): a service worker
//                 (public/sw.js) receives the same JSON and shows the notification.
// On iOS, push exists ONLY for a web app added to the Home Screen — a Safari tab
// has no Notification API at all — so that case gets its own instruction.
import { count } from "./words.js";

/** base64url (the server's VAPID public key) → the Uint8Array subscribe() takes. */
export function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

/** ArrayBuffer / Uint8Array → base64url without padding (to compare keys). */
export function bufferToBase64Url(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** What this browser offers, read once. Takes the global so tests can fake it. */
export function detectEnv(w = globalThis) {
  const nav = w.navigator ?? {};
  const ua = nav.userAgent ?? "";
  // iPadOS reports itself as a Mac; the touch points give it away.
  const isIOS = /iPhone|iPad|iPod/.test(ua) || (nav.platform === "MacIntel" && (nav.maxTouchPoints ?? 0) > 1);
  const standalone = nav.standalone === true || !!w.matchMedia?.("(display-mode: standalone)")?.matches;
  return {
    secure: w.isSecureContext !== false,
    isIOS,
    standalone,
    hasNotification: typeof w.Notification !== "undefined",
    hasWindowPushManager: !!w.pushManager,
    hasWorkerPush: !!nav.serviceWorker && typeof w.PushManager !== "undefined",
    permission: w.Notification?.permission ?? "default",
  };
}

/**
 * The delivery model this environment supports, or why none does.
 *   { model: "declarative" | "worker" | null,
 *     reason: null | "insecure" | "ios-not-installed" | "no-push" }
 */
export function pushSupport(env) {
  if (!env.secure) return { model: null, reason: "insecure" };
  if (env.isIOS && !env.standalone) return { model: null, reason: "ios-not-installed" };
  if (env.hasWindowPushManager) return { model: "declarative", reason: null };
  if (env.hasWorkerPush && env.hasNotification) return { model: "worker", reason: null };
  return { model: null, reason: "no-push" };
}

/** Whether a live subscription was made under the server's CURRENT key. A browser
 *  that does not expose the key is trusted; a mismatch means the operator rotated
 *  the key and the device must be enabled again (its old subscription cannot be
 *  signed for any more). */
export function subscriptionMatchesKey(subscription, vapidPublicKey) {
  const key = subscription?.options?.applicationServerKey;
  if (!key || !vapidPublicKey) return true;
  return bufferToBase64Url(key) === vapidPublicKey;
}

/** "iPhone · Safari", "Android · Chrome", … from a User-Agent string. */
export function deviceLabel(ua) {
  const s = ua ?? "";
  let device = "Device";
  if (/iPhone/.test(s)) device = "iPhone";
  else if (/iPad/.test(s)) device = "iPad";
  else if (/Android/.test(s)) device = "Android";
  else if (/Macintosh|Mac OS X/.test(s)) device = "Mac";
  else if (/Windows/.test(s)) device = "Windows";
  else if (/Linux|CrOS/.test(s)) device = "Linux";
  let browser = null;
  if (/EdgiOS|Edg\//.test(s)) browser = "Edge";
  else if (/CriOS|Chrome\//.test(s)) browser = "Chrome";
  else if (/FxiOS|Firefox\//.test(s)) browser = "Firefox";
  else if (/Safari\//.test(s)) browser = "Safari";
  return browser ? `${device} · ${browser}` : device;
}

/** The status line for a state the athlete cannot change from the card. */
export function supportLine(support) {
  switch (support.reason) {
    case "insecure":
      return "Notifications need a secure (https) connection.";
    case "ios-not-installed":
      return "On iPhone, add Traen to your Home Screen first — Share, then Add to Home Screen — and enable notifications from there.";
    case "no-push":
      return "This browser does not support web push notifications.";
    default:
      return "";
  }
}

/** The card's one-line state: enabled here, off here, or blocked. */
export function stateLine({ permission, thisDevice, stale, deviceCount }) {
  if (permission === "denied") {
    return "Blocked for this app in your phone's settings — allow notifications there, then reload.";
  }
  if (thisDevice) return "On for this device.";
  if (stale) return "This device was enabled under an old key — enable it again to keep receiving notifications.";
  if (deviceCount > 0) return `Off on this device — on for ${count(deviceCount, "other")}.`;
  return "Off — no device is enabled yet.";
}
