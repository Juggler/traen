// The design rules that hold across the whole dashboard, read from its sources: each one a drift that
// shipped once and that no single component's test would notice.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(import.meta.dirname, "..");

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(svelte|css|js)$/.test(name) && !name.endsWith(".test.js") ? [path] : [];
  });
}
/** A Svelte file's stylesheet, comments out. */
const style = (text) => [...text.matchAll(/<style>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join("\n")
  .replace(/\/\*[\s\S]*?\*\//g, "");

// Every `var(--name)` the dashboard reads must be defined somewhere it can inherit from. An undefined
// custom property fails silently: the declaration computes to its initial value, so a border simply
// vanishes and a fill goes transparent. SessionReportCard shipped that way: `--rule`, `--surface-0`,
// `--surface-1` exist nowhere, so the post-session card and its fields rendered as bare text on the page.
describe("CSS custom properties", () => {
  it("are all defined before they are read", () => {
    const defined = new Set();
    const reads = [];
    for (const path of files(SRC)) {
      const text = readFileSync(path, "utf8");
      // A definition: `--name:` in a stylesheet or a style attribute, a
      // `style:--name` directive, or a `setProperty("--name", …)` call.
      for (const m of text.matchAll(/(--[\w-]+)\s*:/g)) defined.add(m[1]);
      for (const m of text.matchAll(/style:(--[\w-]+)/g)) defined.add(m[1]);
      for (const m of text.matchAll(/setProperty\(\s*["'](--[\w-]+)/g)) defined.add(m[1]);
      // A read with no fallback. `var(--name, fallback)` is deliberate and
      // allowed; a name built at runtime (`var(--z${n})`) is not a plain read.
      for (const m of text.matchAll(/var\(\s*(--[\w-]+)(?![\w$-])\s*(,)?/g)) {
        if (!m[2]) reads.push({ name: m[1], file: relative(SRC, path) });
      }
    }
    const undefinedReads = reads.filter((r) => !defined.has(r.name)).map((r) => `${r.name} in ${r.file}`);
    expect([...new Set(undefinedReads)]).toEqual([]);
  });
});

// m003 ARCH-001: tokens.css names every text size, radius and space the redesign uses, so a
// shared component reads them through var(--…) rather than writing its own pixels. Border
// widths, icon boxes and the 44 px targets are measurements, not the scale, and stay in px.
describe("the redesign's shared components", () => {
  const SHARED = ["SessionHero", "IntensityProfile", "FigureBlock", "Button", "SegmentedControl", "SectionHeader",
                  "PhotoFrame", "Sheet", "SideNav"];
  // The rest of the shell (SideNav is in SHARED). BottomNav and TopBar still set a few spaces and
  // radii in pixels (the tab's padding and its focus ring's radius, the top bar's safe-area sums), so
  // only their text is held to the scale until they join SHARED.
  const SHELL = ["BottomNav", "TopBar"];
  const PROPERTY = new RegExp(
    "(?:^|[;{\\s])(font|font-size|border(?:-(?:top|bottom)-(?:left|right))?-radius"
    + "|(?:padding|margin)(?:-(?:top|right|bottom|left|inline|block)(?:-(?:start|end))?)?|(?:row-|column-)?gap)"
    + "\\s*:\\s*([^;}]*)", "g",
  );
  const PIXELS = /(?<![\w.-])(?!0px)\d*\.?\d+px/;
  /** Each declaration of a component's stylesheet that writes pixels: the component, property and value. */
  const pixels = (name) => {
    const source = readFileSync(join(SRC, "lib", "components", `${name}.svelte`), "utf8");
    const css = (source.match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "").replace(/\/\*[\s\S]*?\*\//g, "");
    return [...css.matchAll(PROPERTY)].filter((m) => PIXELS.test(m[2])).map((m) => ({ name, property: m[1], value: m[2].trim() }));
  };
  const said = (found) => found.map((f) => `${f.name}: ${f.property}: ${f.value}`);

  it("take their text sizes, radii and spacing from the tokens", () => {
    expect(said(SHARED.flatMap(pixels))).toEqual([]);
  });

  it("set the shell's text on the type scale", () => {
    expect(said(SHELL.flatMap(pixels).filter((f) => f.property === "font" || f.property === "font-size"))).toEqual([]);
  });
});

// Text for a screen reader only is one global class, `.sr` in app.css: a component that wrote its own
// copy drifted to another technique or another name (twelve copies, two of each).
describe("the screen-reader-only rule", () => {
  it("is written once, in app.css, and no component restates it", () => {
    const app = readFileSync(join(SRC, "app.css"), "utf8");
    const rule = app.match(/(?:^|\n)\.sr\s*\{([^}]*)\}/)?.[1] ?? "";
    expect(rule).toContain("clip-path: inset(50%)");
    expect(rule).toContain("clip: rect(0 0 0 0)");
    const copies = files(SRC).filter((path) => path.endsWith(".svelte"))
      .filter((path) => /(?:^|[\s}])\.sr(?:-only)?\s*\{/.test(readFileSync(path, "utf8").match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? ""))
      .map((path) => relative(SRC, path));
    expect(copies).toEqual([]);
  });
});

// DESIGN.md: orange marks the one action, and a chip is only for choosing, never for stating. The
// design audit of 2026-12-03 found the orange chip tint on states ("Set by you", "First choice", an
// injury's "Active", "This device", a drill's tag): the tint stays only on an answer the athlete chose.
describe("the orange chip tint", () => {
  it("fills only a chosen answer", () => {
    const fills = [];
    for (const path of files(SRC)) {
      for (const line of readFileSync(path, "utf8").split("\n")) {
        if (!/background:\s*var\(--accent-chip-bg\)/.test(line)) continue;
        const selector = line.trim().split("{")[0].trim();
        if (!/\.(selected|chosen|on)\b/.test(selector)) fills.push(`${relative(SRC, path)}: ${selector}`);
      }
    }
    expect(fills).toEqual([]);
  });
});

// One look for "selected" (DESIGN.md, Controls; the design audit of 2026-12-03 found four): a chosen answer
// takes the accent's tint, a view of the same figures the segmented control's white chip, a part of a
// screen the tab's underline. The black chip the sport filter and the chart's axis wore is gone, and a
// selection filled in ink would bring it back.
describe("a selected control", () => {
  it("is never filled in ink", () => {
    const fills = [];
    for (const path of files(SRC)) {
      for (const line of readFileSync(path, "utf8").split("\n")) {
        if (!/background:\s*var\(--ink-\d\)/.test(line)) continue;
        const selector = line.trim().split("{")[0].trim();
        if (/\.(selected|chosen|on|active)\b|aria-(pressed|checked|selected)="true"/.test(selector)) {
          fills.push(`${relative(SRC, path)}: ${selector}`);
        }
      }
    }
    expect(fills).toEqual([]);
  });
});

// DESIGN.md: photos stand only on the session card and Today's cards. Stats has none (WP24, the owner's
// call of 2026-11-08, its HRV and resting heart rate cards included), and Week's slim one went in redesign
// round 22. Every photo is PhotoFrame's (the only `<img>`), so where it is drawn is where photos stand.
describe("a photo", () => {
  it("is drawn by the session card and Today alone", () => {
    const drawers = files(SRC).filter((path) => path.endsWith(".svelte") && !path.endsWith("PhotoFrame.svelte"))
      .filter((path) => /<PhotoFrame\b|<img\b|<picture\b/.test(readFileSync(path, "utf8")))
      .map((path) => relative(SRC, path));
    expect(drawers.sort()).toEqual(["lib/components/SessionHero.svelte", "lib/components/Today.svelte"]);
  });
});

// One caption rule (DESIGN.md, non-negotiable 3; m003 UX-002, UX-013): uppercase belongs only to the
// screen title (TopBar) and the wordmark (SideNav), and an in-card caption is app.css's one `.cap`, so no
// component restates its look. A module's heading is SectionHeader's.
describe("captions", () => {
  const sources = files(SRC).filter((path) => /\.(svelte|css)$/.test(path))
    .map((path) => ({ rel: relative(SRC, path), text: readFileSync(path, "utf8") }));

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
      || /^lib\/components\/(Profile|BodyCard|EntriesCard|InjuriesCard|Shoes|Zones|Notifications|Suggest|SideNav|ExpectedLine|ZoneCompareBar|SwimReportTable|SetTableCompare)\.svelte$/.test(f.rel));
    const restated = owned.filter((f) => /\.cap\b[^{]*\{[^}]*\b(font|color)\s*:/.test(style(f.text))).map((f) => f.rel);
    expect(restated).toEqual([]);
    expect(readFileSync(join(SRC, "app.css"), "utf8")).toMatch(/\n\.cap \{/);
  });
});

// DESIGN.md, Disabled buttons: a disabled button is a flat panel, never a dashed edge (UI review 2026-12-02).
// A component's own disabled button (aria-disabled, or :disabled on a button-like class) follows Button's
// rule; a disabled field (input, select, textarea) keeps its dashed edge.
describe("a disabled button", () => {
  it("has no dashed edge, in any component", () => {
    const dashed = [];
    for (const path of files(SRC).filter((p) => p.endsWith(".svelte"))) {
      for (const [, selector, body] of style(readFileSync(path, "utf8")).matchAll(/([^{}]+)\{([^}]*)\}/g)) {
        const parts = selector.split(",").map((s) => s.trim())
          .filter((s) => /aria-disabled="true"|:disabled/.test(s) && !/^(input|select|textarea)\b/.test(s));
        if (parts.length && /dashed/.test(body)) dashed.push(`${relative(SRC, path)}: ${parts.join(", ")}`);
      }
    }
    expect(dashed).toEqual([]);
  });
});

// Two iPhone guards live in app.css, and nothing but a real iPhone would notice either one going missing.
// 1. iOS Safari zooms the page when a focused text field or dropdown computes under 16px, and never zooms
//    back out. The coarse-pointer backstop lifts every keyboard-opening control to 16px; `select` was once
//    missing from it, which left every dropdown in the app at 14px.
// 2. iOS Safari enlarges text when the phone turns sideways unless `-webkit-text-size-adjust` says not to,
//    and the Stats reel's immersive mode is exactly a phone turned sideways.
describe("app.css on an iPhone", () => {
  const css = readFileSync(join(SRC, "app.css"), "utf8");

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
