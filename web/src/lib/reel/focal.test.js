import { describe, it, expect } from "vitest";
import { focalTransform, activeIndex, innerScrollTakes, wheelToHorizontal, FOCAL_DEFAULTS } from "./focal.js";

describe("focalTransform", () => {
  it("is identity at the focal center", () => {
    const t = focalTransform(0, 1000);
    expect(t.scale).toBeCloseTo(1);
    expect(t.opacity).toBeCloseTo(1);
    expect(t.parallax).toBeCloseTo(0);
  });

  it("reaches the floor at/after the falloff distance, parallax signed by side", () => {
    const right = focalTransform(1000, 1000);
    expect(right.scale).toBeCloseTo(FOCAL_DEFAULTS.minScale);
    expect(right.opacity).toBeCloseTo(FOCAL_DEFAULTS.minOpacity);
    expect(right.parallax).toBeCloseTo(FOCAL_DEFAULTS.parallaxMax);

    const left = focalTransform(-2000, 1000); // clamps
    expect(left.scale).toBeCloseTo(FOCAL_DEFAULTS.minScale);
    expect(left.parallax).toBeCloseTo(-FOCAL_DEFAULTS.parallaxMax);
  });

  it("interpolates linearly between center and falloff", () => {
    const t = focalTransform(500, 1000);
    expect(t.scale).toBeCloseTo(0.91);   // 1 - 0.5*(1-0.82)
    expect(t.opacity).toBeCloseTo(0.75); // 1 - 0.5*(1-0.5)
    expect(t.parallax).toBeCloseTo(12);  // 0.5 * 24
  });

  it("is identity under reduced motion regardless of distance", () => {
    const t = focalTransform(1000, 1000, { reducedMotion: true });
    expect(t).toEqual({ scale: 1, opacity: 1, parallax: 0 });
  });
});

describe("activeIndex", () => {
  it("returns the index of the card nearest the viewport center", () => {
    expect(activeIndex([100, 200, 300], 210)).toBe(1);
  });
  it("returns -1 for no cards", () => {
    expect(activeIndex([], 5)).toBe(-1);
  });
});

describe("wheelToHorizontal", () => {
  it("leaves a plain vertical wheel to the page, and steps the reel with Shift", () => {
    expect(wheelToHorizontal(0, 50)).toBe(0);
    expect(wheelToHorizontal(0, 50, true)).toBe(50);
  });
  it("leaves horizontal-dominant wheel to native (returns 0)", () => {
    expect(wheelToHorizontal(50, 0)).toBe(0);
    expect(wheelToHorizontal(10, 10)).toBe(0);
  });
});

describe("innerScrollTakes", () => {
  const list = (scrollTop) => ({ scrollTop, scrollHeight: 460, clientHeight: 280, scrolls: true });
  const plain = { scrollTop: 0, scrollHeight: 300, clientHeight: 300, scrolls: false };

  it("gives the wheel to a list inside the card while the list can move that way", () => {
    expect(innerScrollTakes([plain, list(0)], 60)).toBe(true); // top of the list, scrolling down
    expect(innerScrollTakes([list(100)], -60)).toBe(true); // mid-list, scrolling up
  });

  it("hands the wheel back to the reel at the list's end", () => {
    expect(innerScrollTakes([list(180)], 60)).toBe(false); // bottom reached, scrolling down
    expect(innerScrollTakes([list(0)], -60)).toBe(false); // top reached, scrolling up
  });

  it("ignores boxes that do not scroll", () => {
    expect(innerScrollTakes([plain], 60)).toBe(false);
    expect(innerScrollTakes([{ ...list(0), scrolls: false }], 60)).toBe(false);
    expect(innerScrollTakes([list(0)], 0)).toBe(false);
  });
});
