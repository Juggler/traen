import { describe, expect, it } from "vitest";
import { fnv1a } from "./hash.js";

describe("fnv1a", () => {
  it("is the standard 32-bit FNV-1a, unsigned", () => {
    expect(fnv1a("")).toBe(0x811c9dc5);
    expect(fnv1a("a")).toBe(0xe40c292c);
    expect(fnv1a("foobar")).toBe(0xbf9cf968);
  });

  it("reads by code point, as the Plan tab's digest always has, so a stored flag still matches", () => {
    // The digest planTab.svelte.js kept before it used this hash, written out.
    const byCodePoint = (text) => {
      let h = 0x811c9dc5;
      for (const ch of text) { h ^= ch.codePointAt(0); h = Math.imul(h, 0x01000193) >>> 0; }
      return h;
    };
    expect(fnv1a("runner😀@example.org")).toBe(byCodePoint("runner😀@example.org"));
  });
});
