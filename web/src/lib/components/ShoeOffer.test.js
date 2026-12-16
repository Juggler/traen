import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import ShoePick from "./ShoePick.svelte";
import { resetShoeWrites } from "../shoes.svelte.js";
import { fast, planned as plannedShoe, soft } from "../fixtures/shoes.js";
import { json } from "../testing.js";

// WP46 PR 2: after the athlete changes a planned run's shoe, the answer may carry an offer naming the run's kind
// ("Use <shoe> for every <kind> run"); one tap sets the pin, ignoring it changes nothing else.
const planned = (over = {}) => plannedShoe({ warning: null, options: [soft, fast], kind: "easy", kind_label: "Easy run",
                                             ...over });
const OFFER = { kind: "easy", label: "Easy run", shoe_id: "c", sentence: "Use Fast pair for every Easy run" };
const changed = (offer) => json({ session_id: "s_easy100042", shoe_id: "c", chosen_by: "athlete", rule_row: "easy",
                                  offer });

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

const text = () => target.textContent.replace(/\s+/g, " ");
const buttons = () => [...target.querySelectorAll("button")].map((b) => b.textContent.trim());
function choose(value) {
  const select = target.querySelector("select");
  select.value = value;
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

describe("the offer on a planned run", () => {
  it("appears after a change, and one tap pins the kind", async () => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(
      url === "/api/shoes/kinds/easy" ? json({ shoes: [], table: [] }) : changed(OFFER),
    )));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    expect(buttons()).not.toContain("Use Fast pair for every Easy run");
    choose("c");
    await vi.waitFor(() => expect(buttons()).toContain("Use Fast pair for every Easy run"));
    [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === OFFER.sentence).click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([u]) => u === "/api/shoes/kinds/easy")).toBe(true));
    const [, init] = fetch.mock.calls.find(([u]) => u === "/api/shoes/kinds/easy");
    expect([init.method, JSON.parse(init.body)]).toEqual(["PUT", { shoe_id: "c" }]);
    await vi.waitFor(() => expect(text()).toContain("Easy run → Fast pair"));
    expect(text()).toContain("Set by you");
    expect(buttons()).not.toContain(OFFER.sentence);
  });

  it("is not there when the answer carries none (a test, a run with no kind, the table's own shoe)", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(changed(null))));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned({ kind: null }) } });
    choose("c");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    flushSync();
    expect(buttons().some((b) => b.startsWith("Use "))).toBe(false);
  });

  it("ignored, it changes nothing else: no pin is sent", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(changed(OFFER))));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    choose("c");
    await vi.waitFor(() => expect(buttons()).toContain(OFFER.sentence));
    expect(fetch.mock.calls.map(([u]) => u)).toEqual(["/api/sessions/s_easy100042/shoe"]);
  });

  it("a refused pin keeps the offer and says why", async () => {
    vi.stubGlobal("fetch", vi.fn((url) => Promise.resolve(
      url === "/api/shoes/kinds/easy" ? json({ detail: "That shoe is retired." }, 409) : changed(OFFER),
    )));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    choose("c");
    await vi.waitFor(() => expect(buttons()).toContain(OFFER.sentence));
    [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === OFFER.sentence).click();
    await vi.waitFor(() => expect(text()).toContain("That shoe is retired."));
    expect(buttons()).toContain(OFFER.sentence);
  });
});
