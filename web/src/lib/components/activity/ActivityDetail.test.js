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
    const axis = () => target.querySelector('[role="radiogroup"][aria-label="X axis"]');
    await vi.waitFor(() => expect(axis()).not.toBeNull());
    const [time, distance] = axis().querySelectorAll('[role="radio"]');
    expect(time.getAttribute("aria-checked")).toBe("true");
    expect(distance.getAttribute("aria-checked")).toBe("false");
    expect(distance.disabled).toBe(false);
    expect(distance.getAttribute("aria-disabled")).toBe("true");
    expect(distance.title).toBe("No distance recorded");
    distance.click();
    await new Promise((settled) => setTimeout(settled, 0));
    expect(time.getAttribute("aria-checked")).toBe("true");
  });

  it("writes its sport and day in sentence case, and its captions as the Session screen does", async () => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null }
      : { ...payload, estimated_load: true, headline: { ...payload.headline, load_score: 42 } }))));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    expect(target.querySelector(".head .cap").textContent).toBe("Tue 10 Nov · Run");
    // An estimate is said where the load is, not as a chip on the card (DESIGN.md: chips only to choose).
    const load = [...target.querySelectorAll(".page .row")].find((r) => r.querySelector(".lab")?.textContent === "Load");
    expect(load.querySelector(".sub").textContent).toBe("estimated");
    expect(target.querySelector(".head .est")).toBeNull();
    // The overview holds what the card does not say, its groups named for what they hold: here a load alone.
    expect([...target.querySelectorAll(".page .cap")].map((el) => el.textContent)).toEqual(["Training load"]);
    [...target.querySelectorAll(".tab")].find((el) => el.textContent === "Laps").click();
    await vi.waitFor(() => expect(target.querySelector(".page .cap")?.textContent).toBe("Splits · 1 lap"));
  });

  // The redesign of 12-02 (DESIGN.md): the page the session's "View activity data" opens says done as the
  // session does, leads with its figures, and sets no sentence written for the athlete's Claude on the
  // screen (the critic of 12-02: a wrist-sensor caveat telling the reader what not to attribute, in orange).
  it("says done as the session does, leads with its figures, and speaks to the athlete", async () => {
    const statement = "HR came from the watch's wrist optical sensor. Use the HR, but do not attribute a high-intensity reading.";
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null } : {
      ...payload, linkage: { status: "completed", title: "Easy run", session_id: "s_1" },
      headline: { duration_s: 2700, distance_km: 7.5, avg_pace: "6:00", avg_hr: 140,
                  hr_provenance: { source: "wrist_optical", state: "observed_caveated", statement } },
    }))));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    const card = target.querySelector(".head");
    expect([card.classList.contains("done"), card.querySelector(".state")?.textContent]).toEqual([true, "Done"]);
    expect(card.querySelector(".badge")).toBeNull();
    expect([...card.querySelectorAll(".fig")].map((f) => f.textContent.replace(/\s+/g, " ").trim()))
      .toEqual(["45:00 Duration", "7.5km Distance", "6:00/km Avg pace", "140bpm Avg HR"]);
    expect(target.textContent).not.toContain("do not attribute");
    const sensor = [...target.querySelectorAll(".page .row")].find((r) => r.querySelector(".lab")?.textContent === "HR sensor");
    // The sensor by name; its validity caveat is written for the athlete's Claude (DESIGN.md).
    expect([sensor.querySelector(".val").textContent, sensor.querySelector(".sub")]).toEqual(["Wrist", null]);
    expect(target.textContent).not.toContain("hard efforts");
    expect(target.querySelector(".accent")).toBeNull();
  });

  // A swim's pace is the stored one alone (traen/analytics/swim_pace.py): 2 000 m over 40 logged minutes is
  // 2:00/100 m with the wall rest in, a pace the overview and the query leave blank. A run keeps its fallback.
  it("shows a swim's stored pace or none, and works a run's out from its time and distance", async () => {
    const read = (sport, headline) => ({ ...payload, sport, headline: { duration_s: 2400, distance_km: 2, ...headline } });
    let answer = read("swim", {});
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null } : answer))));
    const figs = () => [...target.querySelectorAll(".head .fig")].map((f) => f.textContent.replace(/\s+/g, " ").trim());
    for (const [sport, headline, expected] of [
      ["swim", {}, ["40:00 Duration", "2,000m Distance"]],
      ["swim", { avg_pace: "1:40" }, ["40:00 Duration", "2,000m Distance", "1:40/100 m Avg pace"]],
      ["run", {}, ["40:00 Duration", "2km Distance", "20:00/km Avg pace"]],
    ]) {
      answer = read(sport, headline);
      activityStore.byKey = {};
      app = mount(ActivityDetail, { target, props: { key: "1001" } });
      await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
      expect(figs()).toEqual(expected);
      await unmount(app);
      app = null;
    }
  });

  // Round 17 (12-03): the card says the plan under its figures, and "How it went", which then held only
  // "Duration 45 min 45 min" under the card's 45:00, goes; a row the card does not state keeps it.
  it("says the result once: the card says the plan, and How it went keeps only what the card lacks", async () => {
    const execution = { session_id: "s_1", status: "completed", score: 100, adherence_verdict: null,
      components: [{ name: "duration", value: 100, weight: 1 }],
      deltas: [{ metric: "duration", label: "Duration", planned: 45, actual: 45, planned_label: "45 min", actual_label: "45 min" }] };
    const read = (ex) => ({ ...payload, linkage: { status: "completed", title: "Easy run", session_id: "s_1" },
      headline: { duration_s: 2700, distance_km: 7.5 }, execution: ex });
    let answer = read(execution);
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(json(url.endsWith("/report") ? { report: null } : answer))));
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    const figs = () => [...target.querySelectorAll(".head .fig")].map((f) => f.textContent.replace(/\s+/g, " ").trim());
    expect(figs().slice(0, 2)).toEqual(["45:00 Duration", "7.5km Distance"]);
    expect(target.querySelector(".head .planned").textContent).toBe("Planned 45 min");
    expect(target.querySelector("#activity-result")).toBeNull();
    expect(target.textContent).not.toContain("How it went");

    await unmount(app);
    activityStore.byKey = {};
    answer = read({ ...execution, deltas: [...execution.deltas,
      { metric: "load", label: "Load", planned: 50, actual: 42, planned_label: "50", actual_label: "42", delta_label: "−8" }] });
    app = mount(ActivityDetail, { target, props: { key: "1001" } });
    await vi.waitFor(() => expect(target.querySelector(".tabs")).not.toBeNull());
    const result = target.querySelector("#activity-result")?.closest("section");
    const rows = [...result.querySelectorAll("tbody tr")]
      .map((tr) => [...tr.cells].map((c) => c.textContent.replace(/\s+/g, " ").trim()).join(" "));
    expect(rows).toEqual(["Load 50 42−8"]);
  });
});
