import { afterEach, describe, expect, it, vi } from "vitest";
import { fullWeek } from "./fixtures/profile.js";
import { entryWrites } from "./ownEntries.svelte.js";
import { json } from "./testing.js";

const week = fullWeek();
const track = week.fixed[1];

describe("the writes of an entry", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("name the entry and the revision that was shown", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(week)));
    const writes = entryWrites("/api/schedule");
    const entry = { schedule_type: "fixed", title: "Track night", weekday: "wed", sport: "run", minutes: 75, coached: false, note: null };
    await writes.add(entry);
    await writes.change(week.time, entry);
    await writes.remove(track);
    await writes.remove(track, false);
    await writes.undo(week.time);
    expect(fetch.mock.calls.map(([url, init]) => [init.method, url, JSON.parse(init.body)])).toEqual([
      ["POST", "/api/schedule", entry],
      ["PATCH", "/api/schedule/i_time", { revision: 2, entry }],
      ["PATCH", "/api/schedule/i_track", { revision: 1, removed: true }],
      ["PATCH", "/api/schedule/i_track", { revision: 1, removed: false }],
      ["POST", "/api/schedule/i_time/undo", { revision: 2 }]]);
  });
});
