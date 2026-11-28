import { describe, test, expect } from "vitest";
import {
  bufferToBase64Url,
  deviceLabel,
  pushSupport,
  stateLine,
  subscriptionMatchesKey,
  supportLine,
  urlBase64ToUint8Array,
} from "./push.js";

const KEY = "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM";

describe("key conversion", () => {
  test("base64url → bytes → base64url round-trips an 87-char VAPID key to 65 bytes", () => {
    const bytes = urlBase64ToUint8Array(KEY);
    expect(bytes.length).toBe(65);
    expect(bytes[0]).toBe(0x04); // an uncompressed P-256 point
    expect(bufferToBase64Url(bytes)).toBe(KEY);
    expect(bufferToBase64Url(bytes.buffer)).toBe(KEY);
  });
});

describe("pushSupport", () => {
  const base = {
    secure: true, isIOS: false, standalone: false, hasNotification: true,
    hasWindowPushManager: false, hasWorkerPush: true, permission: "default",
  };
  test("declarative wins when the window exposes pushManager", () => {
    expect(pushSupport({ ...base, hasWindowPushManager: true })).toEqual({ model: "declarative", reason: null });
  });
  test("falls back to a service worker elsewhere", () => {
    expect(pushSupport(base)).toEqual({ model: "worker", reason: null });
  });
  test("an iPhone Safari tab is told to install first, whatever it exposes", () => {
    expect(pushSupport({ ...base, isIOS: true, hasWindowPushManager: true })).toEqual({
      model: null, reason: "ios-not-installed",
    });
    expect(pushSupport({ ...base, isIOS: true, standalone: true, hasWindowPushManager: true }).model).toBe("declarative");
  });
  test("insecure and no-push are named", () => {
    expect(pushSupport({ ...base, secure: false }).reason).toBe("insecure");
    expect(pushSupport({ ...base, hasWorkerPush: false }).reason).toBe("no-push");
    expect(pushSupport({ ...base, hasNotification: false }).reason).toBe("no-push");
  });
  test("every reason has a line; supported states have none", () => {
    for (const reason of ["insecure", "ios-not-installed", "no-push"]) {
      expect(supportLine({ model: null, reason }).length).toBeGreaterThan(10);
    }
    expect(supportLine({ model: "declarative", reason: null })).toBe("");
    expect(supportLine({ model: null, reason: "ios-not-installed" })).toContain("Home Screen");
  });
});

describe("subscriptionMatchesKey", () => {
  test("trusts a subscription that does not expose its key", () => {
    expect(subscriptionMatchesKey(null, KEY)).toBe(true);
    expect(subscriptionMatchesKey({ options: {} }, KEY)).toBe(true);
  });
  test("detects a rotated server key", () => {
    const sub = { options: { applicationServerKey: urlBase64ToUint8Array(KEY).buffer } };
    expect(subscriptionMatchesKey(sub, KEY)).toBe(true);
    expect(subscriptionMatchesKey(sub, "B" + KEY.slice(1, -1) + "A")).toBe(false);
  });
});

describe("deviceLabel", () => {
  test("names the common phones and browsers", () => {
    expect(deviceLabel("Mozilla/5.0 (iPhone; CPU iPhone OS 18_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.4 Mobile/15E148 Safari/604.1")).toBe("iPhone · Safari");
    expect(deviceLabel("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36")).toBe("Android · Chrome");
    expect(deviceLabel("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.4 Safari/605.1.15")).toBe("Mac · Safari");
    expect(deviceLabel("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0")).toBe("Windows · Edge");
    expect(deviceLabel("Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0")).toBe("Linux · Firefox");
    expect(deviceLabel(null)).toBe("Device");
  });
});

describe("stateLine", () => {
  test("says where this device stands", () => {
    expect(stateLine({ permission: "denied", thisDevice: null, stale: false, deviceCount: 0 })).toContain("Blocked");
    expect(stateLine({ permission: "granted", thisDevice: { id: "ps_1" }, stale: false, deviceCount: 1 })).toBe("On for this device.");
    expect(stateLine({ permission: "granted", thisDevice: null, stale: true, deviceCount: 1 })).toContain("old key");
    expect(stateLine({ permission: "default", thisDevice: null, stale: false, deviceCount: 2 })).toBe("Off on this device — on for 2 others.");
    expect(stateLine({ permission: "default", thisDevice: null, stale: false, deviceCount: 1 })).toBe("Off on this device — on for 1 other.");
    expect(stateLine({ permission: "default", thisDevice: null, stale: false, deviceCount: 0 })).toBe("Off — no device is enabled yet.");
  });
});
