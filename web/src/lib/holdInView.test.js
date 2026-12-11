// A desktop's held column (holdInView.js): held only while it fits what its scroller shows inside its
// padding, and fitted again when the window changes. The test DOM lays nothing out, so the heights are set.
import { afterEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { fitsHeld, holdInView } from "./holdInView.js";

afterEach(() => vi.unstubAllGlobals());

describe("fitsHeld", () => {
  it("holds a card no taller than the scroller shows", () => {
    expect(fitsHeld(520, 664)).toBe(true);
    expect(fitsHeld(664, 664)).toBe(true);
    expect(fitsHeld(665, 664)).toBe(false);
  });
  it("holds nothing not laid out", () => {
    expect(fitsHeld(0, 664)).toBe(false);
  });
});

describe("holdInView", () => {
  it("marks the node held while it fits inside its scroller's padding, and fits it again on a resize", () => {
    const { window } = new JSDOM(`<!doctype html><body>
      <main id="scroller" style="overflow-y: auto; padding: 26px"><div><div id="held"></div></div></main></body>`);
    vi.stubGlobal("window", window);
    vi.stubGlobal("document", window.document);
    vi.stubGlobal("getComputedStyle", (el) => window.getComputedStyle(el));
    const scroller = window.document.getElementById("scroller");
    const held = window.document.getElementById("held");
    let shown = 716;
    let height = 520;
    Object.defineProperty(scroller, "clientHeight", { get: () => shown });
    Object.defineProperty(held, "offsetHeight", { get: () => height });

    const stop = holdInView(held);
    expect(held.hasAttribute("data-held")).toBe(true);
    // A shorter window: 560 px less the padding's 52 shows 508, too little for the 520 px card.
    shown = 560;
    window.dispatchEvent(new window.Event("resize"));
    expect(held.hasAttribute("data-held")).toBe(false);
    // A card exactly as tall as what 716 px shows inside the padding is held.
    shown = 716;
    height = 664;
    window.dispatchEvent(new window.Event("resize"));
    expect(held.hasAttribute("data-held")).toBe(true);
    // Detached, the attachment fits nothing more.
    stop();
    shown = 100;
    window.dispatchEvent(new window.Event("resize"));
    expect(held.hasAttribute("data-held")).toBe(true);
  });
});
