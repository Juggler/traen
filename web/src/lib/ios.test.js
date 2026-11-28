// Two iPhone guards live in app.css, and nothing but a real iPhone would notice
// either one going missing — so this test notices instead.
//
// 1. iOS Safari zooms the page when a focused text field or dropdown computes
//    under 16px, and never zooms back out. The coarse-pointer backstop lifts every
//    keyboard-opening control to 16px; `select` was once missing from it, which
//    left every dropdown in the app at 14px.
// 2. iOS Safari enlarges text when the phone turns sideways unless
//    `-webkit-text-size-adjust` says not to — and the Stats reel's immersive mode
//    is exactly a phone turned sideways.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(join(import.meta.dirname, "..", "app.css"), "utf8");

describe("app.css on an iPhone", () => {
  it("lifts every keyboard-opening control to 16px on a touch screen", () => {
    const block = css.match(/@media \(pointer: coarse\)\s*\{([\s\S]*?)\}\s*\}/)?.[1] ?? "";
    const [selectors = "", body = ""] = block.split("{");
    const list = selectors.split(",").map((s) => s.trim());
    expect(list).toContain("textarea");
    expect(list).toContain("select");
    expect(list.some((s) => s.startsWith("input"))).toBe(true);
    expect(body).toMatch(/font-size:\s*16px\s*!important/);
  });

  it("stops iOS enlarging text when the phone turns sideways", () => {
    expect(css).toMatch(/html\s*\{[^}]*-webkit-text-size-adjust:\s*100%/);
  });
});
