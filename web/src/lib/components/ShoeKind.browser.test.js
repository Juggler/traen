import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import ShoePick from "./ShoePick.svelte";
import { resetShoeWrites, shoeWrites } from "../shoes.svelte.js";
import { interactions } from "../interactions.svelte.js";
import { grey, planned as plannedShoe } from "../fixtures/shoes.js";
import { json } from "../testing.js";

// The kind of run on a planned run's shoe (WP46 PR 3, part 2), as traen/schemas/shoes.py serves it: "Read as:
// <label>", "Set by you" when the athlete set it, and "Change kind" listing the kinds (never "Test") and
// "traen's reading", behind the row's Change with the shoe's own control.
const KINDS = [
  ["race", "Race or race-pace run"], ["track_intervals", "Track session"],
  ["fast_intervals", "Fast intervals off the track"], ["tempo", "Tempo, threshold or fartlek"],
  ["long_quality", "Long run with quality"], ["long", "Long run"], ["easy", "Easy run"],
  ["hills_mixed", "Hills or mixed run"], ["general", "General run"], ["trail", "Trail run"],
].map(([kind, label]) => ({ kind, label }));
const PLAN = "Kind from the plan's workout type; the session's text was not read.";
const planned = (over = {}) => plannedShoe({
  warning: null, kind: "easy", kind_label: "Easy run", kind_source: "model", kind_line: "Read as: Easy run", kinds: KINDS,
  ...over,
});

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  resetShoeWrites();
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const show = (view) => { app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view } }); };
const readAs = () => target.querySelector(".kind .read")?.textContent ?? null;
const setBy = () => target.querySelector(".kind .setby")?.textContent ?? null;
const control = () => target.querySelector(".kind select");
function chooseKind(value) {
  control().value = value;
  control().dispatchEvent(new Event("change", { bubbles: true }));
}

describe("the kind of a planned run", () => {
  it("reports the kind traen read, with no mark", () => {
    show(planned());
    expect(readAs()).toBe("Read as: Easy run");
    expect(setBy()).toBeNull();
    expect(target.querySelector(".kind label").textContent).toContain("Change kind");
  });

  it("offers every kind by its label and traen's reading, never Test", () => {
    show(planned());
    const options = [...control().options].map((o) => [o.value, o.textContent]);
    expect(options).toEqual([["", "traen's reading"], ...KINDS.map((k) => [k.kind, k.label])]);
    expect(options.some(([, label]) => label === "Test")).toBe(false);
    expect(control().value).toBe(""); // traen's reading stands
  });

  it("marks a kind the athlete set, and the control shows it", () => {
    show(planned({ kind: "long", kind_label: "Long run", kind_source: "athlete", kind_line: "Kind: Long run", rule_line: "Long run → daily shoe",
                   shoe: grey }));
    expect(readAs()).toBe("Kind: Long run");
    expect(setBy()).toBe("Set by you");
    expect(control().value).toBe("long");
  });

  it("keeps the existing sentence when the kind came from the plan's workout type", () => {
    show(planned({ kind: "tempo", kind_label: "Tempo, threshold or fartlek", kind_source: "plan", kind_line: "Kind: Tempo, threshold or fartlek",
                   rule_line: `Tempo, threshold or fartlek → tempo shoe; you have none, so: daily shoe (stand-in). ${PLAN}`,
                   shoe: grey }));
    expect(readAs()).toBe("Kind: Tempo, threshold or fartlek");
    expect(target.querySelector(".sub").textContent.endsWith(PLAN)).toBe(true);
    expect(setBy()).toBeNull();
  });

  it("shows a test's kind with no extra sentence, and the control is there", () => {
    show(planned({ kind: "test", kind_label: "Test", kind_source: "plan", kind_line: "Kind: Test", rule_line: "Test → the shoe of your last test" }));
    expect(readAs()).toBe("Kind: Test");
    expect(target.querySelector(".sub").textContent).toBe("Test → the shoe of your last test");
    expect(control()).not.toBeNull();
    expect(control().value).toBe("");
  });

  it("shows a test with no shoe its kind beside the prompt", () => {
    show(planned({ shoe: null, chosen_by: null, rule_line: null, prompt: "Pick the shoe you test in.",
                   kind: "test", kind_label: "Test", kind_source: "plan", kind_line: "Kind: Test" }));
    expect(target.querySelector(".none").textContent).toBe("Pick the shoe you test in.");
    expect(readAs()).toBe("Kind: Test");
  });

  it("has the control but no line where no kind was read", () => {
    show(planned({ kind: null, kind_label: null, kind_source: null, kind_line: null, chosen_by: "athlete", rule_line: null }));
    expect(readAs()).toBeNull();
    expect(control()).not.toBeNull();
  });

  it("sets a kind at once, writes it, clears an offer and the pages read again", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({
      session_id: "s_easy100042", shoe_id: "b", chosen_by: "job", kind: "long", kind_label: "Long run",
      kind_source: "athlete" }))));
    shoeWrites.offers = { s_easy100042: { kind: "easy", label: "Easy run", shoe_id: "a", sentence: "Use Soft pair for every Easy run" } };
    const before = interactions.planVersion;
    show(planned());
    chooseKind("long");
    flushSync();
    expect(readAs()).toBe("Kind: Long run");
    expect(setBy()).toBe("Set by you");
    expect(shoeWrites.offers.s_easy100042).toBeUndefined();
    const [url, init] = fetch.mock.calls[0];
    expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/sessions/s_easy100042/kind", "PUT", { kind: "long" }]);
    await vi.waitFor(() => expect(interactions.planVersion).toBe(before + 1));
  });

  it("goes back to traen's reading", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({
      session_id: "s_easy100042", shoe_id: "a", chosen_by: "job", kind: "easy", kind_label: "Easy run",
      kind_source: "model" }))));
    show(planned({ kind: "long", kind_label: "Long run", kind_source: "athlete", kind_line: "Kind: Long run" }));
    chooseKind("");
    flushSync();
    expect(setBy()).toBeNull();
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ kind: null });
  });

  it("takes a refused change back and shows the server's sentence", async () => {
    let answer;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    show(planned());
    chooseKind("long");
    flushSync();
    expect(readAs()).toBe("Kind: Long run");
    answer(json({ detail: "A run already done or past keeps its kind." }, 409));
    await vi.waitFor(() => expect(target.querySelector(".kind .err")?.textContent)
      .toBe("A run already done or past keeps its kind."));
    expect(readAs()).toBe("Read as: Easy run");
    expect(setBy()).toBeNull();
  });
});
