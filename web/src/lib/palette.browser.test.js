// Wearing a palette (palette.js, D283): the root takes its name, this browser keeps it, and the theme-color
// a phone paints its status bar in takes the palette's page colour, read from the --app-bg token.
import { afterEach, describe, expect, it, vi } from "vitest";
import { PALETTES, wearPalette } from "./palette.js";

/** A computed style whose --app-bg is `page` once the root wears `palette` (jsdom cascades no custom property). */
const styled = (palette, page) => (el) => ({
  getPropertyValue: (name) => (name === "--app-bg" && el.dataset.palette === palette ? ` ${page}` : ""),
});

describe("wearing a palette", () => {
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
