import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import ActivityDetail from "./ActivityDetail.svelte";
import { activityStore } from "../../activity.svelte.js";
import { auth } from "../../auth.svelte.js";
import { json } from "../../testing.js";

// What /api/activity/{key} answers (traen/schemas/activity_detail.py), cut to what the page draws:
// a run with laps and streams, so it has more than one section. Synthetic.
const payload = {
  key: "1001", sport: "run", date: "2026-11-10", duration_minutes: 40, headline: { duration_s: 2400 },
  laps: [{ duration_s: 300, distance_m: 1000 }], streams: { step_s: 1, channels: { hr: [120, 130] } },
};

let app;
let target;
beforeEach(() => {
  auth.email = "athlete@example.com"; auth.checked = true;
  activityStore.byKey = {}; activityStore.error = null; activityStore.loading = false;
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the activity page", () => {
  it("a failed read says so with a Try again that reads it again, busy while it does", async () => {
    let fail = true;
    let release;
    vi.stubGlobal("fetch", vi.fn((url) => {
      if (url.endsWith("/report")) return Promise.resolve(json({ report: null }));
      if (fail) return Promise.resolve(json({ detail: "boom" }, 500));
      return new Promise((resolve) => { release = () => resolve(json(payload)); });
    }));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')).not.toBeNull());
    expect(target.querySelector('[role="alert"]').textContent).toContain("Couldn’t load this activity");

    fail = false;
    target.querySelector('[role="alert"] button').click();
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    await vi.waitFor(() => expect(target.querySelector('[role="alert"] button')?.textContent).toContain("Trying again…"));
    expect(target.querySelector('[role="alert"] button').getAttribute("aria-busy")).toBe("true");
    release();
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    expect(target.querySelector('[role="alert"]')).toBeNull();
  });

  it("says which section is showing", async () => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null } : payload))));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    const current = () => [...target.querySelectorAll(".tab")].filter((el) => el.getAttribute("aria-current") === "true")
      .map((el) => el.textContent);
    expect(current()).toEqual(["Overview"]);
    [...target.querySelectorAll(".tab")].find((el) => el.textContent === "Laps").click();
    await vi.waitFor(() => expect(current()).toEqual(["Laps"]));
  });

  it("the charts' axis toggle says which axis is on, and keeps Distance focusable when there is none", async () => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null } : payload))));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    [...target.querySelectorAll(".tab")].find((el) => el.textContent === "Charts").click();
    await vi.waitFor(() => expect(target.querySelector(".toggle")).not.toBeNull());
    const [time, distance] = target.querySelectorAll(".toggle button");
    expect(time.getAttribute("aria-pressed")).toBe("true");
    expect(distance.getAttribute("aria-pressed")).toBe("false");
    expect(distance.disabled).toBe(false);
    expect(distance.getAttribute("aria-disabled")).toBe("true");
    distance.click();
    await new Promise((settled) => setTimeout(settled, 0));
    expect(time.getAttribute("aria-pressed")).toBe("true");
  });

  it("writes its sport and day in sentence case, and its captions as the Session screen does", async () => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null }
      : { ...payload, estimated_load: true }))));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    expect(target.querySelector(".head .cap").textContent).toBe("Run · Tue 10 Nov");
    expect(target.querySelector(".head .est").textContent).toBe("Estimated");
    expect([...target.querySelectorAll(".page .cap")].map((el) => el.textContent)).toContain("Time & distance");
    [...target.querySelectorAll(".tab")].find((el) => el.textContent === "Laps").click();
    await vi.waitFor(() => expect(target.querySelector(".page .cap")?.textContent).toBe("Splits · 1 lap"));
  });
});
