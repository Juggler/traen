import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import ActivityIndex from "./ActivityIndex.svelte";
import { activityStore } from "../../activity.svelte.js";
import { auth } from "../../auth.svelte.js";
import { json } from "../../testing.js";

// What /api/activities answers (traen/app/rest.py): the recent list. Synthetic rows.
const entry = { key: "1001", sport: "run", title: "Easy run", date: "2026-11-10", duration_min: 40,
                distance_km: 8.1, load_score: 42, estimated_load: false };

let app;
let target;

beforeEach(() => {
  auth.email = "athlete@example.com"; auth.checked = true;  // a screen reads for a signed-in account
  activityStore.index = []; activityStore.indexLimit = 0; activityStore.error = null;
  activityStore.indexError = null;
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the activity list", () => {
  it("a failed list read shows an error with a retry, not a skeleton", async () => {
    let fail = true;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(
      fail ? json({ detail: "boom" }, 500) : json({ activities: [entry] }),
    )));
    app = mount(ActivityIndex, { target });
    await vi.waitFor(() => expect(target.querySelector('[role="alert"]')).not.toBeNull());
    const alert = target.querySelector('[role="alert"]').textContent;
    expect(alert).toContain("Couldn’t load your activities");
    expect(alert).toContain("HTTP 500");
    expect(alert).not.toContain("Check your connection");  // a server error is not the athlete's connection
    expect(activityStore.error).toBeNull();  // the activity page's own error is not the list's

    fail = false;
    target.querySelector('[role="alert"] button').click();
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    expect(target.querySelector('[role="alert"]')).toBeNull();
  });

  it("opened again after the app has refreshed once, a list it already holds is not read again", async () => {
    // What a refresh brings is read by the refresh itself (invalidateActivityIndex empties the
    // store first); an open later in the session finds the list current and paints it.
    activityStore.index = [entry]; activityStore.indexLimit = 120;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [entry] }))));
    app = mount(ActivityIndex, { target, props: { refreshVersion: 3 } });
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    await new Promise((settled) => setTimeout(settled, 0));
    expect(fetch).not.toHaveBeenCalled();
  });

  it("titles itself under the top bar's heading and says which sport it is filtered to", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [entry] }))));
    app = mount(ActivityIndex, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    expect(target.querySelector("h1")).toBeNull();
    expect(target.querySelector("h2").textContent).toBe("Recent activities");
    // The filter is the switch Stats uses for its ranges: one radio group, one look for "selected".
    const filters = () => [...target.querySelectorAll('[role="radiogroup"][aria-label="Filter by sport"] [role="radio"]')];
    const name = (el) => el.querySelector(".t").textContent;
    const checked = () => filters().filter((el) => el.getAttribute("aria-checked") === "true").map(name);
    expect(checked()).toEqual(["All"]);
    filters().find((el) => name(el) === "Swim").click();
    await vi.waitFor(() => expect(checked()).toEqual(["Swim"]));
    // Every sport the list holds has its filter, strength too.
    expect(filters().map(name)).toEqual(["All", "Run", "Bike", "Swim", "Strength"]);
  });

  it("marks an estimated load as the app marks an estimate, and its week's total too, never in a chip", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [
      { ...entry, load_score: 42, estimated_load: true }, { ...entry, key: "1002", load_score: 50, estimated_load: false }] }))));
    app = mount(ActivityIndex, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(2));
    const rows = [...target.querySelectorAll(".list .row")];
    expect(rows[0].querySelector(".sub").textContent).toMatch(/· ≈ 42 load$/);
    expect(rows[1].querySelector(".sub").textContent).toMatch(/· 50 load$/);
    expect(target.querySelector(".est")).toBeNull();
    expect(target.querySelector(".wh .tot").textContent).toMatch(/≈ 92 load$/);
  });

  it("writes a row's time as every duration on its own is written: 40 min, never 40m", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [entry, { ...entry, key: "1002", duration_min: 95 }] }))));
    app = mount(ActivityIndex, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(2));
    const rows = [...target.querySelectorAll(".list .row")].map((r) => r.textContent);
    expect(rows[0]).toContain("40 min");
    expect(rows[0]).not.toContain("40m");
    expect(rows[1]).toContain("1:35 h");
  });

  it("names an untitled row by its sport, as the activity's own page titles it: Other", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activities: [{ ...entry, sport: "other", title: null }] }))));
    app = mount(ActivityIndex, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".list .row")).toHaveLength(1));
    expect(target.querySelector(".list .row .ttl").textContent).toBe("Other");
  });
});
