import { describe, test, expect } from "vitest";
import { shouldPost, SEEN_TTL_MS } from "./seen.js";

describe("shouldPost", () => {
  test("always posts when never posted before", () => {
    expect(shouldPost(null, 1000)).toBe(true);
    expect(shouldPost(undefined, 1000)).toBe(true);
  });

  test("throttles inside the TTL, posts at and past it", () => {
    const t0 = 1_000_000;
    expect(shouldPost(t0, t0 + SEEN_TTL_MS - 1)).toBe(false);
    expect(shouldPost(t0, t0 + SEEN_TTL_MS)).toBe(true);
    expect(shouldPost(t0, t0 + SEEN_TTL_MS + 1)).toBe(true);
  });

  test("honours a custom ttl", () => {
    expect(shouldPost(0, 5, 10)).toBe(false);
    expect(shouldPost(0, 10, 10)).toBe(true);
  });
});
