// The palettes palette.js offers are the ones tokens.css declares, in its order, the default first
// (D283), and a palette asked for in the address is kept in this browser until it is cleared.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { addressQuery, choosePalette, PALETTES, wearPalette } from "./palette.js";

const css = readFileSync(join(import.meta.dirname, "tokens.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

/** A Storage double: what setItem keeps, getItem returns. */
function memory(initial = {}) {
  const kept = new Map(Object.entries(initial));
  return {
    getItem: (key) => (kept.has(key) ? kept.get(key) : null),
    setItem: (key, value) => kept.set(key, String(value)),
    removeItem: (key) => kept.delete(key),
  };
}

describe("the colour palettes", () => {
  it("are tokens.css's, in its order, the default's block also naming bare :root", () => {
    const declared = [...css.matchAll(/:root\[data-palette="([a-z][a-z0-9-]*)"\]/g)].map((m) => m[1]);
    expect(PALETTES).toEqual(declared);
    expect(css).toContain(`:root, :root[data-palette="${PALETTES[0]}"] {`);
  });

  it("wear the default until one is asked for, then keep the one asked for until it is cleared", () => {
    const storage = memory();
    expect(choosePalette("", storage)).toBe(PALETTES[0]);
    expect(choosePalette("?palette=classic", storage)).toBe("classic");
    expect(choosePalette("", storage)).toBe("classic");
    expect(choosePalette("?palette=", storage)).toBe(PALETTES[0]);
    expect(choosePalette("", storage)).toBe(PALETTES[0]);
  });

  it("clear the kept one for a name that is no palette, and never wear it", () => {
    const storage = memory({ "traen.palette": "classic" });
    expect(choosePalette("?palette=neon", storage)).toBe(PALETTES[0]);
    expect(storage.getItem("traen.palette")).toBeNull();
    expect(choosePalette("", memory({ "traen.palette": "neon" }))).toBe(PALETTES[0]);
  });

  it("are asked for before the # or after the route, where a link to a screen ends", () => {
    expect(addressQuery({ search: "", hash: "#/stats?palette=classic" })).toBe("palette=classic");
    expect(addressQuery({ search: "?palette=classic", hash: "#/today" })).toBe("palette=classic");
    expect(addressQuery({ search: "", hash: "#/today" })).toBe("");
    expect(choosePalette(addressQuery({ search: "", hash: "#/stats/cons.heatmap?palette=classic" }), memory())).toBe("classic");
  });

  it("still wear one asked for when the browser refuses storage", () => {
    const refused = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() {} };
    expect(choosePalette("?palette=classic", refused)).toBe("classic");
    expect(choosePalette("", refused)).toBe(PALETTES[0]);
    expect(choosePalette("?palette=classic", null)).toBe("classic");
  });
});

// Wearing a palette (palette.js, D283): the root takes its name, this browser keeps it, and the theme-color
// a phone paints its status bar in takes the palette's page colour, read from the --app-bg token.
describe("wearing a palette", () => {
  /** A computed style whose --app-bg is `page` once the root wears `palette` (jsdom cascades no custom property). */
  const styled = (palette, page) => (el) => ({
    getPropertyValue: (name) => (name === "--app-bg" && el.dataset.palette === palette ? ` ${page}` : ""),
  });

  afterEach(() => {
    localStorage.clear();
    document.head.innerHTML = "";
    delete document.documentElement.dataset.palette;
    vi.unstubAllGlobals();
  });

  it("names the palette on the root, keeps it, and gives theme-color its page colour", () => {
    document.head.innerHTML = '<meta name="theme-color" content="#FAF6F0">';
    vi.stubGlobal("getComputedStyle", styled("classic", "#F5F6F7"));
    expect(wearPalette(document, "?palette=classic")).toBe("classic");
    expect(document.documentElement.dataset.palette).toBe("classic");
    expect(document.querySelector('meta[name="theme-color"]').getAttribute("content")).toBe("#F5F6F7");
    expect(wearPalette(document, "")).toBe("classic");
  });

  it("wears the default with no ask, and leaves theme-color as written when the page colour is not read", () => {
    document.head.innerHTML = '<meta name="theme-color" content="#FAF6F0">';
    vi.stubGlobal("getComputedStyle", styled("none", "#000000"));
    expect(wearPalette(document, "")).toBe(PALETTES[0]);
    expect(document.documentElement.dataset.palette).toBe(PALETTES[0]);
    expect(document.querySelector('meta[name="theme-color"]').getAttribute("content")).toBe("#FAF6F0");
  });
});
