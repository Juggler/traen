import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import RecentActivities from "./RecentActivities.svelte";
import { activityStore } from "../../activity.svelte.js";
import { localToday } from "../../dates.js";
import { json } from "../../testing.js";

// What /api/activities answers (traen/app/rest.py). Synthetic row.
const entry = { key: "1001", sport: "run", title: "Easy run", date: "2026-11-10", duration_min: 40,
                distance_km: 8.1, load_score: 42, estimated_load: false };

let app;
let target;

beforeEach(() => {
  activityStore.index = []; activityStore.indexLimit = 0; activityStore.indexError = null;
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the Today recent-activities card", () => {
  it("a failed first read can be retried and then lists the rows", async () => {
    let fail = true;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(
      fail ? json({ detail: "boom" }, 500) : json({ activities: [entry] }),
    )));
    app = mount(RecentActivities, { target });
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')).not.toBeNull());
    expect(target.querySelector('[role="alert"]').textContent).toContain("HTTP 500");

    fail = false;
    target.querySelector('[role="alert"] button').click();
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    expect(target.querySelector('[role="alert"]')).toBeNull();
  });

  it("dates a row from another year with its year, as the Activities list does", async () => {
    const lastYear = String(Number(localToday().slice(0, 4)) - 1);
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [{ ...entry, date: `${lastYear}-12-30` }] }))));
    app = mount(RecentActivities, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    expect(target.querySelector(".list .row .date").textContent).toContain(`30 Dec ${lastYear}`);
  });
});
