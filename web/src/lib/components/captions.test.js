// One caption rule (wiki/ui-ux.md, non-negotiable 3; m003 UX-002, UX-013): uppercase belongs only to
// the screen title (TopBar) and the wordmark (SideNav), and an in-card caption is app.css's one
// `.cap`, so no component restates its look. A module's heading is SectionHeader's.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(import.meta.dirname, "..", "..");

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(svelte|css)$/.test(name) ? [path] : [];
  });
}
const sources = files(SRC).map((path) => ({ rel: relative(SRC, path), text: readFileSync(path, "utf8") }));
const style = (text) => [...text.matchAll(/<style>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join("\n");

describe("captions", () => {
  it("are never set in capitals: uppercase is the screen title's and the wordmark's", () => {
    const upper = sources.filter((f) => /text-transform:\s*uppercase/.test(f.text)).map((f) => f.rel).sort();
    expect(upper).toEqual(["lib/components/SideNav.svelte", "lib/components/TopBar.svelte"]);
  });

  it("are never typed in capitals either (a short abbreviation such as RPE aside): only the wordmark is", () => {
    const typed = sources.filter((f) => f.rel.endsWith(".svelte"))
      .flatMap((f) => [...f.text.replace(/<style>[\s\S]*?<\/style>/g, "").matchAll(/>\s*([A-Z]{4,}(?: [A-Z]{2,})*)\s*</g)]
        .map((m) => m[1]).filter((word) => word !== "TRAEN").map((word) => `${f.rel}: ${word}`));
    expect(typed).toEqual([]);
  });

  it("take their look from app.css's one rule: the activity screens, the Profile family, the chart kit and the session tables restate none", () => {
    const owned = sources.filter((f) => /^lib\/components\/(activity|stats)\//.test(f.rel)
      || /^lib\/components\/(Profile|Zones|Notifications|Suggest|SideNav|ShoesCard|ExpectedLine|ZoneCompareBar|SwimReportTable|SetTableCompare)\.svelte$/.test(f.rel));
    const restated = owned.filter((f) => /\.cap\b[^{]*\{[^}]*\b(font|color)\s*:/.test(style(f.text))).map((f) => f.rel);
    expect(restated).toEqual([]);
    expect(readFileSync(join(SRC, "app.css"), "utf8")).toMatch(/\n\.cap \{ font: 600 var\(--fs-meta\) var\(--font-ui\); color: var\(--ink-2\); \}/);
  });
});
