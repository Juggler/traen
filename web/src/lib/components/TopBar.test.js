import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import TopBar from "./TopBar.svelte";
import { bare } from "../testing.js";

// The top bar's Sync stands in one place on every screen (the UI review of 2026-12-02): the freshness
// stamp, which a session opened straight from a link does not have, comes before it, not after.
describe("the top bar", () => {
  const right = (meta) => bare(render(TopBar, { props: { title: "Today", meta } }).body)
    .match(/<div class="right[^"]*">(.*)<\/div>\s*<\/header>/s)[1];

  it("puts the stamp before Sync, so Sync is the last thing on the bar", () => {
    expect(right("Updated 14:16")).toMatch(/^<div class="meta[^"]*">Updated 14:16<\/div>\s*<button[^>]*class="sync/);
  });

  it("draws no stamp without one, and Sync is still last", () => {
    const html = right("");
    expect(html).not.toContain('class="meta');
    expect(html).toMatch(/^\s*<button[^>]*class="sync[\s\S]*<\/button>\s*$/);
  });
});
