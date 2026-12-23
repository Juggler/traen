import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import ActivityDetail from "./ActivityDetail.svelte";
import { activityStore } from "../../activity.svelte.js";
import { auth } from "../../auth.svelte.js";
import { json } from "../../testing.js";

// What /api/activity/{key} answers (traen/schemas/activity_detail.py), cut to what the page draws:
// a run no session planned, with laps and streams. Synthetic.
const payload = {
  key: "1001", sport: "run", title: "Evening run", date: "2026-11-10", start: "18:05", duration_min: 40, session_id: null,
  headline: { duration_s: 2400, distance_km: 8, avg_hr: 140 }, parts: [], zones: {}, peaks: [],
  laps: [{ duration_s: 300, distance_m: 1000 }, { duration_s: 310, distance_m: 1000 }],
  streams: { step_s: 1, channels: { hr: [120, 130] } },
};
const answer = (over = {}) => vi.stubGlobal("fetch", vi.fn((url) =>
  Promise.resolve(json(url.endsWith("/report") ? { report: null } : { ...payload, ...over }))));
const open = async (props = {}) => {
  app = mount(ActivityDetail, { target, props: { key: "1001", ...props } });
  await vi.waitFor(() => expect(target.querySelector(".hero")).not.toBeNull());
};
const text = (el) => el.textContent.replace(/\s+/g, " ").trim();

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
    await vi.waitFor(() => expect(target.querySelector(".hero")).not.toBeNull());
    expect(target.querySelector('[role="alert"]')).toBeNull();
  });

  it("is a done session's screen without a plan: the card, the recording, the record, then the figures", async () => {
    answer();
    await open();
    const card = target.querySelector(".hero");
    expect([card.classList.contains("done"), text(card.querySelector(".state"))]).toEqual([true, "Done"]);
    expect(text(card.querySelector(".eyebrow"))).toBe("Tue 10 Nov, 18:05, Run");
    expect(text(card.querySelector(".title"))).toBe("Evening run");
    expect([...card.querySelectorAll(".fig")].map(text)).toEqual(["40min Duration", "8km Distance", "5:00/km Avg pace", "140bpm Avg HR"]);
    expect([...target.querySelectorAll("h2")].map(text).slice(1)).toEqual(["How it went", "Laps 2", "After the session"]);
    expect(target.querySelector(".chart svg")).not.toBeNull();
    expect(target.querySelector('table[aria-label="Laps"]')).not.toBeNull();
    // Nothing waits behind a tab.
    expect(target.querySelector(".tabs")).toBeNull();
  });

  // The page read a field the payload has not (`duration_minutes`), so every activity was 0 minutes long to
  // the record, and a long one was never offered its fuelling.
  it("hands the record the activity's own duration: a long one is offered its fuelling", async () => {
    const fuelling = () => [...target.querySelectorAll("button")].some((b) => b.textContent.includes("what you ate and drank"));
    answer({ duration_min: 150 });
    await open();
    await vi.waitFor(() => expect(fuelling()).toBe(true));
    await unmount(app);
    activityStore.byKey = {};
    answer();
    await open();
    expect(fuelling()).toBe(false);
  });

  it("says under the trace when the heart rate sensor lost the pulse, and nothing where it did not", async () => {
    answer({ headline: { ...payload.headline, hr_dropout: { affected_seconds: 1620 } } });
    await open();
    expect(text(target.querySelector(".lost"))).toBe(
      "The heart rate sensor read far too low for 27 min of this session, so its heart rate figures are too low as well.");
    await unmount(app);
    activityStore.byKey = {};
    answer();
    await open();
    expect(target.querySelector(".lost")).toBeNull();
  });

  it("an activity that completed a planned session leads to that session, and draws nothing of its own", async () => {
    answer({ session_id: "s_1" });
    const onplanned = vi.fn();
    app = mount(ActivityDetail, { target, props: { key: "1001", onplanned } });
    await vi.waitFor(() => expect(onplanned).toHaveBeenCalledWith("s_1"));
    expect(target.querySelector(".hero")).toBeNull();
    expect(fetch.mock.calls.some(([url]) => url.endsWith("/report"))).toBe(false);
  });

  // The held copy led to its session before the read had answered: an activity the plan has let go of
  // since could never be opened again.
  it("goes by the session the server names now, not the held copy's", async () => {
    activityStore.byKey = { 1001: { ...payload, session_id: "s_gone" } };
    answer();
    const onplanned = vi.fn();
    await open({ onplanned });
    expect(onplanned).not.toHaveBeenCalled();
  });

  it("says so when the read of an activity held with a session fails", async () => {
    activityStore.byKey = { 1001: { ...payload, session_id: "s_1" } };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ detail: "boom" }, 500))));
    const onplanned = vi.fn();
    app = mount(ActivityDetail, { target, props: { key: "1001", onplanned } });
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')).not.toBeNull());
    expect(onplanned).not.toHaveBeenCalled();
  });

  // A watch can summarise a run's dynamics and stream none of them; the fold keyed on the stream alone.
  it("offers a run's dynamics where only their averages were recorded, and none where there are none", async () => {
    const folds = () => [...target.querySelectorAll("h2")].map(text);
    answer({ dynamics: { avg_gct_ms: 240, avg_stride_length_cm: null, read_context: null } });
    await open();
    expect(folds()).toContain("Running dynamics");
    await unmount(app);
    activityStore.byKey = {};
    answer({ dynamics: { avg_gct_ms: null, read_context: { sensor: "wrist" } } });
    await open();
    expect(folds()).not.toContain("Running dynamics");
  });
});
