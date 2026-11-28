import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import SessionDetail from "./SessionDetail.svelte";
import { interactions } from "../interactions.svelte.js";
import { json } from "../testing.js";

// The session screen's own writes, mounted: a comment and the completion tick that did not land say so
// beside their control (interactions.writeErrors), and a failed comment keeps the athlete's text.
const run = () => ({
  id: "s_easy100042", date: "2026-11-28", sport: "run", title: "Easy run", status: "today", duration_min: 40,
  structure: { kind: "endurance", steps: [] }, activity_key: null, execution: null,
});

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  interactions.comments = {};
  interactions.completions = {};
  interactions.writeErrors = {};
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const show = () => {
  app = mount(SessionDetail, { target, props: { session: run(), embedded: true } });
  flushSync();
};
const box = () => target.querySelector("textarea[name=comment]");
const button = (label) => [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === label);
const errorLine = () => target.querySelector(".writeerror")?.textContent ?? null;
const write = (text) => {
  box().value = text;
  box().dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
};

describe("a comment", () => {
  const listed = () => [...target.querySelectorAll(".comment .cbody")].map((c) => c.textContent);
  const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };

  it("shows once while it sends: in the list, out of the box", async () => {
    const answer = deferred();
    vi.stubGlobal("fetch", vi.fn(() => answer.promise));
    show();
    write("Legs heavy for the first 2 km");
    button("Add").click();
    flushSync();
    expect(listed()).toEqual(["Legs heavy for the first 2 km"]);
    expect(box().value).toBe("");
    answer.resolve(json({ id: "c1", body: "Legs heavy for the first 2 km", created_at: "2026-11-28T08:00:00Z" }));
    await vi.waitFor(() => expect(button("Add").getAttribute("aria-busy")).toBeNull());
    expect([listed(), box().value, errorLine()]).toEqual([["Legs heavy for the first 2 km"], "", null]);
  });

  it("that did not land comes back to the box and says so; sent again, it lands", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "boom" }, 500)));
    show();
    write("Legs heavy for the first 2 km");
    button("Add").click();
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t save your note. Try again."));
    expect(box().value).toBe("Legs heavy for the first 2 km");
    expect(listed()).toEqual([]);

    fetch.mockResolvedValueOnce(json({ id: "c1", body: "Legs heavy for the first 2 km", created_at: "2026-11-28T08:00:00Z" }));
    button("Add").click();
    await vi.waitFor(() => expect(errorLine()).toBeNull());
    expect(box().value).toBe("");
    expect(listed()).toEqual(["Legs heavy for the first 2 km"]);
  });

  it("that did not land comes back as it was typed, ahead of a new note the athlete started", async () => {
    const answer = deferred();
    vi.stubGlobal("fetch", vi.fn(() => answer.promise));
    show();
    write("  First note\n");
    button("Add").click();
    flushSync();
    write("Second note");
    answer.resolve(json({ detail: "boom" }, 500));
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t save your note. Try again."));
    // Neither is lost: the failed note keeps its own spacing, the new one follows it.
    expect(box().value).toBe("  First note\nSecond note");
  });

  it("is sent once while its send is on its way", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    show();
    write("Felt fine");
    button("Add").click();
    flushSync();
    write("Felt fine");
    button("Add").click();
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("the completion tick", () => {
  it("that did not land is taken back and says so beside the button", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "boom" }, 500)));
    show();
    button("Mark completed").click();
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t mark it completed. Try again."));
    expect(button("Mark completed").getAttribute("aria-pressed")).toBe("false");
  });
});

describe("a swim", () => {
  const swim = (status) => ({ ...run(), id: "s_swim000042", sport: "swim", title: "Pool swim", status });

  it("dated after today offers no report to send, which the server would refuse (BH-49)", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ job: null })));
    app = mount(SessionDetail, { target, props: { session: swim("planned"), embedded: true } });
    flushSync();
    expect(target.querySelector('[aria-label="Log what you swam"]')).toBeNull();
    expect(fetch).not.toHaveBeenCalled(); // nor asks for a parse in flight
  });

  it("on its day offers the report", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ job: null })));
    app = mount(SessionDetail, { target, props: { session: swim("today"), embedded: true } });
    flushSync();
    expect(target.querySelector('[aria-label="Log what you swam"]')).not.toBeNull();
  });
});

describe("why this session", () => {
  it("opens and closes the plan's notes from one fold, its chevron turning with it", () => {
    app = mount(SessionDetail, { target, props: { session: { ...run(), description: "Keep it conversational." }, embedded: true } });
    flushSync();
    const fold = button("Why this session?");
    const notes = target.querySelector(`#${fold.getAttribute("aria-controls")}`);
    expect([fold.getAttribute("aria-expanded"), notes.hidden, notes.textContent]).toEqual(["false", true, "Keep it conversational."]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), notes.hidden, fold.querySelector(".chev").classList.contains("open")])
      .toEqual(["true", false, true]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), notes.hidden]).toEqual(["false", true]);
  });
});
