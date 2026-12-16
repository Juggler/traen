import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import Notifications from "./Notifications.svelte";
import { json } from "../testing.js";

// What GET /api/notifications serves (traen/app/notifications_api.py): the two switches — check-ins
// (one the athlete's Claude scheduled, and the 8 pm reminder of one still unanswered) and a plan
// change it wrote — in the card's order, each with the server's own copy (the card carries none of
// its own for a kind).
const KINDS = [
  { id: "question", label: "Check-ins", description: "A new check-in is on your dashboard, or today's is still unanswered at 8 pm.",
    enabled: true },
  { id: "plan_change", label: "Plan changes", description: "A planned session was added, changed, moved or removed, or your plan was updated.",
    enabled: false },
];
const settings = (kinds = KINDS) => ({
  configured: true, vapid_public_key: "B".repeat(87), kinds, devices: [], recent: [],
});
const switches = (root) => [...root.querySelectorAll('[role="switch"]')];
const labelOf = (el) => document.getElementById(el.getAttribute("aria-labelledby"))?.textContent;

let app;
let target;

beforeEach(() => {
  document.body.innerHTML = '<div id="card"></div>';
  target = document.querySelector("#card");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the notifications card", () => {
  it("offers two switches, check-ins and plan changes, as the server lists them", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json(settings()))));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    expect(switches(target).map(labelOf)).toEqual(["Check-ins", "Plan changes"]);
    expect(switches(target).map((el) => el.getAttribute("aria-checked"))).toEqual(["true", "false"]);
    expect(target.textContent).toContain("A new check-in is on your dashboard, or today's is still unanswered at 8 pm.");
  });

  it("says what the phone will hear about, with no coach, decision or message in it", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json(settings()))));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    const intro = target.querySelector(".about").textContent.replace(/\s+/g, " ");
    expect(intro).toContain("a check-in is added or your training plan changes");
    expect(intro).toContain("at 8 pm when one of today’s check-ins is still unanswered");
    expect(intro).not.toMatch(/coach|decision|message/i);
  });

  // DESIGN.md, principle 2: a section opens with its answer. The phone's state stood under five lines of
  // explanation (the critic of round 25); it now leads, the explanation under it.
  it("opens with this phone's state, and says what a push carries after it", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json(settings()))));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    const row = target.querySelector(".row");
    const about = target.querySelector(".about");
    expect(row.compareDocumentPosition(about) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(target.querySelector("section.card > .sh h2").textContent).toBe("Notifications");
    // The explanation waits one tap under the state, folded (the critic of round 26).
    const fold = [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === "What a notification shows");
    expect([fold.getAttribute("aria-controls"), fold.getAttribute("aria-expanded"), about.hidden]).toEqual([about.id, "false", true]);
    fold.click();
    await vi.waitFor(() => expect(about.hidden).toBe(false));
  });

  it("says what a push carries, and does not claim it holds nothing beyond the dashboard", async () => {
    // A session change's push body is the reason Claude gave (traen/notifications/dispatch.py,
    // notify_plan_change), or "<what> changed." without one; no dashboard screen shows the reason.
    // A plan item's is fixed (notify_plan_items_change). A check-in's is its question.
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json(settings()))));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    const intro = target.querySelector(".about").textContent.replace(/\s+/g, " ");
    expect(intro).not.toContain("already on the dashboard");
    expect(intro).toContain(
      "A check-in’s notification shows its question; a session change’s shows the reason Claude gave for it, or what changed; "
      + "a change to the plan itself says only “Plan updated”.");
  });

  it("flips a switch by its kind and shows the state the server answers with", async () => {
    const flipped = [KINDS[0], { ...KINDS[1], enabled: true }];
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(json(
      url === "/api/notifications/preferences" ? settings(flipped) : settings(),
    ))));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    switches(target)[1].click();
    await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-checked")).toBe("true"));
    const [, init] = fetch.mock.calls.find(([url]) => url === "/api/notifications/preferences");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body)).toEqual({ plan_change: true });
  });

  it("a switch taken but whose answer was cut off shows the state read again", async () => {
    const flipped = [KINDS[0], { ...KINDS[1], enabled: true }];
    let current = settings();
    vi.stubGlobal("fetch", vi.fn((url) => {
      if (url !== "/api/notifications/preferences") return Promise.resolve(json(current));
      current = settings(flipped);
      return Promise.resolve(new Response('{"configured": tr', { status: 200 }));
    }));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    switches(target)[1].click();
    await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-checked")).toBe("true"));
    expect(switches(target)).toHaveLength(2);
  });

  it("a settings read on its way while two switches flip never flips the second one back", async () => {
    // This browser holds a subscription, so opening the card re-posts it and reads the settings again.
    vi.stubGlobal("isSecureContext", true);
    vi.stubGlobal("Notification", { permission: "granted" });
    vi.stubGlobal("pushManager", {
      getSubscription: async () => ({ toJSON: () => ({ endpoint: "https://push.example/1", keys: {} }), options: {} }),
    });
    let server = KINDS;
    let reads = 0;
    let release;
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (url === "/api/notifications/subscriptions") return Promise.resolve(json({ id: "d1", user_agent: "x" }));
      if (url === "/api/notifications/preferences") {
        const changes = JSON.parse(init.body);
        server = server.map((k) => (k.id in changes ? { ...k, enabled: changes[k.id] } : k));
        return Promise.resolve(json(settings(server)));
      }
      reads += 1;
      if (reads === 1) return Promise.resolve(json(settings(server)));
      const before = settings(server);  // read before either switch flips, answered after both
      return new Promise((resolve) => { release = () => resolve(json(before)); });
    }));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    switches(target)[0].click();
    await vi.waitFor(() => expect(switches(target)[0].getAttribute("aria-checked")).toBe("false"));
    switches(target)[1].click();
    await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-checked")).toBe("true"));
    release();
    await new Promise((resolve) => setTimeout(resolve, 0));
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(5));
    expect(switches(target).map((el) => el.getAttribute("aria-checked"))).toEqual(["false", "true"]);
  });

  it("a failed settings read says it could not load them, with a Try again that reads them again", async () => {
    let fail = true;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(fail ? json({ detail: "boom" }, 500) : json(settings()))));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')).not.toBeNull());
    const alert = target.querySelector('[role="alert"]').textContent;
    expect(alert).toContain("Couldn’t load your notification settings");
    expect(target.textContent).not.toContain("Couldn't update");
    fail = false;
    target.querySelector('[role="alert"] button').click();
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    expect(target.querySelector('[role="alert"]')).toBeNull();
  });

  it("a second switch pressed while the first saves is saved after it, not dropped", async () => {
    let server = KINDS;
    const held = [];
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (url !== "/api/notifications/preferences") return Promise.resolve(json(settings(server)));
      const changes = JSON.parse(init.body);
      return new Promise((resolve) => held.push(() => {
        server = server.map((k) => (k.id in changes ? { ...k, enabled: changes[k.id] } : k));
        resolve(json(settings(server)));
      }));
    }));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    switches(target)[0].click();
    await vi.waitFor(() => expect(held).toHaveLength(1));
    switches(target)[1].click();
    await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-busy")).toBe("true"));
    held[0]();
    await vi.waitFor(() => expect(held).toHaveLength(2));
    held[1]();
    await vi.waitFor(() => expect(switches(target).map((el) => el.getAttribute("aria-checked"))).toEqual(["false", "true"]));
    const puts = fetch.mock.calls.filter(([url]) => url === "/api/notifications/preferences").map(([, i]) => JSON.parse(i.body));
    expect(puts).toEqual([{ question: false }, { plan_change: true }]);
  });

  it("a button acting keeps its place in the keyboard's path: busy, never disabled", async () => {
    const device = { id: "d2", user_agent: "Mozilla/5.0 (iPhone)", last_seen_at: "2026-11-20T08:00:00Z" };
    let release;
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (init?.method === "DELETE") return new Promise((resolve) => { release = () => resolve(new Response(null, { status: 204 })); });
      return Promise.resolve(json({ ...settings(), devices: [device] }));
    }));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(target.querySelector(".ghost")).not.toBeNull());
    const remove = target.querySelector(".ghost");
    remove.focus();
    remove.click();
    await vi.waitFor(() => expect(remove.textContent.trim()).toBe("Removing…"));
    expect(remove.disabled).toBe(false);
    expect(remove.getAttribute("aria-busy")).toBe("true");
    expect(document.activeElement).toBe(remove);
    release();
    await vi.waitFor(() => expect(remove.getAttribute("aria-busy")).toBeNull());
  });

  it("a device seen just after the viewer's midnight reads as that day, not the UTC one", async () => {
    const zone = process.env.TZ;
    process.env.TZ = "Europe/Berlin";
    try {
      const device = { id: "d2", user_agent: "Mozilla/5.0 (iPhone)", last_seen_at: "2026-11-28T23:40:00Z" };
      vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ ...settings(), devices: [device] }))));
      app = mount(Notifications, { target });
      await vi.waitFor(() => expect(target.querySelector(".dmeta")).not.toBeNull());
      expect(target.querySelector(".dmeta").textContent).toContain("Seen Sun 29 Nov");
    } finally {
      if (zone === undefined) delete process.env.TZ;
      else process.env.TZ = zone;
    }
  });

  it("a switch that fails keeps its message when a switch pressed after it saves", async () => {
    let server = KINDS;
    const held = [];
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (url !== "/api/notifications/preferences") return Promise.resolve(json(settings(server)));
      const changes = JSON.parse(init.body);
      return new Promise((resolve) => held.push((ok) => {
        if (!ok) return resolve(json({ detail: "the switch was refused" }, 409));
        server = server.map((k) => (k.id in changes ? { ...k, enabled: changes[k.id] } : k));
        return resolve(json(settings(server)));
      }));
    }));
    app = mount(Notifications, { target });
    await vi.waitFor(() => expect(switches(target)).toHaveLength(2));
    switches(target)[0].click();
    await vi.waitFor(() => expect(held).toHaveLength(1));
    switches(target)[1].click();
    held[0](false);
    await vi.waitFor(() => expect(held).toHaveLength(2));
    held[1](true);
    await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-checked")).toBe("true"));
    await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-busy")).toBeNull());
    expect(switches(target)[0].getAttribute("aria-checked")).toBe("true");
    expect(target.querySelector(".err")?.textContent).toContain("the switch was refused");
  });

  describe("on a device that has notifications on", () => {
    // This browser holds a subscription, so opening the card re-posts it: it is "This device".
    let devices;
    let held;
    beforeEach(() => {
      vi.stubGlobal("isSecureContext", true);
      vi.stubGlobal("Notification", { permission: "granted" });
      vi.stubGlobal("pushManager", {
        getSubscription: async () => ({ toJSON: () => ({ endpoint: "https://push.example/1", keys: {} }), options: {},
                                        unsubscribe: async () => true }),
      });
      devices = [{ id: "d1", user_agent: "Mozilla/5.0 (iPhone)", last_seen_at: "2026-11-20T08:00:00Z" }];
      held = {};
      vi.stubGlobal("fetch", vi.fn((url, init) => {
        const method = init?.method ?? "GET";
        if (url === "/api/notifications/subscriptions") return Promise.resolve(json(devices[0]));
        if (method === "DELETE") {
          return new Promise((resolve) => { held.delete = () => {
            const gone = !devices.some((d) => url.endsWith(`/${d.id}`));
            devices = devices.filter((d) => !url.endsWith(`/${d.id}`));
            resolve(new Response(null, { status: gone ? 404 : 204 }));
          }; });
        }
        if (url === "/api/notifications/test") {
          return new Promise((resolve) => { held.test = () => resolve(json({ delivered: 2, skipped: null })); });
        }
        if (url === "/api/notifications/preferences") {
          const changes = JSON.parse(init.body);
          return Promise.resolve(json({ ...settings(KINDS.map((k) => (k.id in changes ? { ...k, enabled: changes[k.id] } : k))), devices }));
        }
        return Promise.resolve(json({ ...settings(), devices }));
      }));
    });

    it("a test's notice stays when a switch pressed while it sent saves after it", async () => {
      app = mount(Notifications, { target });
      await vi.waitFor(() => expect(target.querySelector(".chip")?.textContent).toBe("This device"));
      [...target.querySelectorAll(".act")].find((el) => el.textContent.includes("Send a test")).click();
      await vi.waitFor(() => expect(held.test).toBeTypeOf("function"));
      switches(target)[1].click();
      held.test();
      await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-checked")).toBe("true"));
      await vi.waitFor(() => expect(switches(target)[1].getAttribute("aria-busy")).toBeNull());
      expect(target.querySelector(".ok")?.textContent).toBe("Sent to 2 devices — check the lock screen.");
    });

    it("Remove pressed on this device while Turn off takes it acts on nothing that is gone", async () => {
      app = mount(Notifications, { target });
      await vi.waitFor(() => expect(target.querySelector(".chip")?.textContent).toBe("This device"));
      [...target.querySelectorAll(".act")].find((el) => el.textContent.includes("Turn off")).click();
      await vi.waitFor(() => expect(held.delete).toBeTypeOf("function"));
      const first = held.delete;
      target.querySelector(".ghost").click();
      first();
      await vi.waitFor(() => expect(target.querySelector(".ghost")).toBeNull());
      await new Promise((settled) => setTimeout(settled, 0));
      expect(held.delete).toBe(first);  // no second DELETE for the row Turn off already took
      expect(fetch.mock.calls.filter(([, i]) => i?.method === "DELETE")).toHaveLength(1);
      expect(target.querySelector(".err")).toBeNull();
    });
  });
});
