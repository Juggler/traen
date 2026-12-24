import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import EffortAsk from "./EffortAsk.svelte";
import { auth } from "../auth.svelte.js";
import { sessionReports } from "../interactions.svelte.js";
import { json } from "../testing.js";
import { liveProps } from "../testing.svelte.js";

const ask = (over = {}) => ({ activity_key: "a_hard", sport: "bike", date: "2026-12-20", effort: "20 min", percent: 94, ...over });

describe("Today's question about a hard session", () => {
  let app;
  let target;
  const text = (sel) => target.querySelector(sel)?.textContent.replace(/\s+/g, " ").trim() ?? null;
  const press = (word) => {
    [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === word).click();
    flushSync();
  };
  let asked;
  const show = async (question, props = { today: "2026-12-24", refreshVersion: 0 }) => {
    asked = question;
    app = mount(EffortAsk, { target, props });
    await settled();
  };
  const settled = async () => {
    for (let i = 0; i < 5; i += 1) { await Promise.resolve(); await new Promise((r) => setTimeout(r)); flushSync(); }
  };
  beforeEach(() => {
    sessionReports.byKey = {};
    target = document.body.appendChild(document.createElement("div"));
    vi.stubGlobal("fetch", vi.fn(async (url) => json(
      String(url).includes("/api/effort-ask") ? { ask: asked } : { report: { effort_label: "all_out" } })));
    auth.email = "athlete@example.test"; auth.checked = true;
  });
  afterEach(() => {
    if (app) unmount(app);
    app = null;
    target.remove();
    vi.unstubAllGlobals();
    auth.email = null;
  });

  it("names the session by its day and says why it asks", async () => {
    await show(ask());
    expect(text(".title")).toBe("How hard was Sunday’s ride?");
    expect(text(".body")).toBe("Its best 20 min came to 94% of your estimate that morning. Only you know if there was more.");
    unmount(app);
    await show(ask({ date: "2026-12-23", sport: "run", effort: "5 km", percent: 103 }));
    expect(text(".title")).toBe("How hard was yesterday’s run?");
    expect(text(".body")).toContain("Its best 5 km was 3% over your estimate that morning.");
  });

  it("saves the answer alone and stays for the next question, through a fresh read of Today", async () => {
    const props = liveProps({ today: "2026-12-24", refreshVersion: 0 });
    await show(ask(), props);
    press("All out");
    expect(text(".answers")).toContain("Did you start it fresh?");
    press("Yes");
    const saves = () => fetch.mock.calls.filter(([url]) => String(url).includes("/api/activities/a_hard/report"));
    await vi.waitFor(() => expect(saves()).toHaveLength(1), { timeout: 3000 });
    const [, sent] = saves()[0];
    expect(JSON.parse(sent.body)).toEqual({ effort_label: "all_out", fresh: true, minutes_in_reserve: null });
    await vi.waitFor(() => { flushSync(); expect(text(".save")).toBe("Saved"); });
    asked = null;
    props.refreshVersion = 1;
    await settled();
    expect(fetch.mock.calls.filter(([url]) => String(url).includes("/api/effort-ask"))).toHaveLength(2);
    expect(text(".title")).toBe("How hard was Sunday’s ride?");
    // Left open into the next day, it lets the answered ride go and asks the next question, blank.
    asked = ask({ activity_key: "a_run", sport: "run", date: "2026-12-25" });
    Object.assign(props, { today: "2026-12-25", refreshVersion: 2 });
    await settled();
    expect(text(".title")).toBe("How hard was today’s run?");
    expect(target.querySelectorAll('[aria-pressed="true"]')).toHaveLength(0);
  });

  it("sends only what was answered here, so an answer their Claude took meanwhile stays", async () => {
    await show(ask());
    press("Hard");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2), { timeout: 3000 });
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ effort_label: "hard" });
    press("Hard");  // taken back: what was sent is cleared
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3), { timeout: 3000 });
    expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({ effort_label: null });
  });

  it("leaves once the session's own page has the answer, and is not there without a question", async () => {
    sessionReports.byKey = { a_hard: { effort_label: "normal" } };
    await show(ask());
    expect(target.textContent.trim()).toBe("");
    unmount(app);
    await show(null);
    expect(target.textContent.trim()).toBe("");
  });
});
