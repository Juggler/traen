import { describe, test, expect } from "vitest";
import { render } from "svelte/server";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import SessionRow from "./SessionRow.svelte";
import { bare } from "../testing.js";

const base = { id: "s_1", sport: "run", title: "Easy Run", status: "planned", duration_min: 40 };

// m003 UX-009: the done state by a mark and a word, never colour alone; the duration with its unit.
describe("SessionRow state", () => {
  test("a done session says Done and how closely it followed the plan", () => {
    const session = { ...base, status: "completed", execution: { adherence_verdict: "as_prescribed" } };
    const { body } = render(SessionRow, { props: { session } });
    expect(body).toMatch(/class="mark done[ "]/);
    expect(body).toContain("Done");
    expect(body).toContain("As planned");
  });

  // DESIGN.md principle 3: planned says nothing, the date already does (the design critic of
  // 2026-12-03 found "Planned" the heaviest word on seven rows of a week); nor does today's, which its
  // band says ("To do" stood on today's rows alone, the design audit of 2026-12-03).
  test("missed has its word; a planned session's line and today's say no state", () => {
    expect(render(SessionRow, { props: { session: { ...base, status: "missed" } } }).body).toContain("Missed");
    for (const status of ["planned", "today"]) {
      const body = render(SessionRow, { props: { session: { ...base, status } } }).body;
      expect(body).not.toContain("Planned");
      expect(body).not.toContain("To do");
      expect(body).not.toContain('class="mark');
    }
  });

  // DESIGN.md, Rows: the numbers ride the line under the title, so the title keeps the row's width (the
  // time sat in a column on the right and cut every title near it short, the design audit of 2026-12-03),
  // in one order, time first, so the time stands at one place down the week; the state stands at the
  // line's end, outside the figures, so it never pushes them along ("Done · 45 min" set the time at
  // three places down one week, the design critic of 2026-12-03).
  test("the figures lead the line, time first, the state ends it, and the row ends in a chevron", () => {
    const words = (s) => [...s.matchAll(/>([^<>]+)</g)].map((m) => m[1].trim()).filter(Boolean);
    const figs = (body) => words(bare(body).match(/<span class="figs[^"]*">((?:\s*<span[^>]*>[^<]*<\/span>)*)\s*<\/span>/)?.[1] ?? "");
    const planned = render(SessionRow, { props: { session: { ...base, duration_min: 90, key: true, estimated_distance_label: "18 km" } } }).body;
    expect(figs(planned)).toEqual(["1:30 h", "≈ 18 km", "Key"]);
    expect(bare(planned)).toMatch(/<\/span><\/span>\s*<svg class="go/);
    const covered = { metric: "distance", label: "Distance", planned_label: "18 km", actual_label: "17.6 km" };
    const done = render(SessionRow, { props: { session: { ...base, status: "completed", duration_min: 90, key: true,
      execution: { adherence_verdict: "as_prescribed", deltas: [covered] } } } }).body;
    expect(figs(done)).toEqual(["1:30 h", "17.6 km", "Key", "As planned"]);
    expect(bare(done)).toMatch(/<\/span>\s*<span class="st done[^"]*">.*Done<\/span><\/span><\/span>\s*<svg class="go/s);
  });

  test("the sport is said in words, and a key session says Key in its line", () => {
    const { body } = render(SessionRow, { props: { session: { ...base, duration_min: 90, key: true } } });
    expect(body).toContain('<span class="sr');
    expect(body).toContain(", Run, key session<");
    expect(body).toMatch(/<span class="key[^"]*" aria-hidden="true">Key<\/span>/);
    expect(body).not.toContain('class="tag'); // Key is a word, never a chip
  });

  // The design audit of 2026-12-03: the target sat in a right-hand column under the time, and a pace
  // wider than that column ran over the state word beside it ("Ru4:47–5:07 /km") and squeezed the
  // title to a word. It now sits in the meta line, which cuts it short.
  test("the main target sits in the line under the title, absolute where the threshold is known", () => {
    const step = (target) => ({ kind: "work", intent: "work", name: "Steady", measure: "30 min", intensity_target: target,
                                profile: { duration_s: 1800, intensity: 0.8 } });
    const session = (target) => ({ ...base, structure: { kind: "endurance", steps: [step(target)] } });
    const meta = (body) => bare(body).match(/<span class="figs[^"]*">((?:\s*<span[^>]*>[^<]*<\/span>)*)\s*<\/span>/)?.[1] ?? "";
    const abs = { of: "ftp", relative: "98% FTP", is_relative: false, value: "245", unit: "W" };
    const absBody = render(SessionRow, { props: { session: session(abs) } }).body;
    expect(meta(absBody)).toContain(">245 W<");
    expect(absBody).not.toContain("amtcol");
    const rel = { of: "ftp", relative: "98% FTP", is_relative: true, value: null, unit: null };
    expect(meta(render(SessionRow, { props: { session: session(rel) } }).body)).toContain(">98% FTP<");
    // The distance and the target are whole items apart, so the line drops one rather than cutting a
    // figure ("4:47–5:07 …", "≈ 8.…" on the critic's capture); the distance comes first, as the time's
    // second figure (DESIGN.md, Rows: time · distance · load).
    const far = { ...session(abs), estimated_distance_label: "30 km" };
    expect([...meta(bare(render(SessionRow, { props: { session: far } }).body))
      .matchAll(/<span class="(?:fact|dist)[^"]*">([^<]*)<\/span>/g)].map((m) => m[1])).toEqual(["≈ 30 km", "245 W"]);
  });

  // The round-1 hard fail (UX-014): on the selected row's panel colour, the partial word (--partial)
  // falls just under 4.5:1. Wherever a row sits on the panel (the selected row, today's band), that
  // word takes ink and only the mark keeps the colour.
  test("on the panel colour, the words that miss 4.5:1 there take ink", () => {
    const tokens = readFileSync(join(import.meta.dirname, "..", "tokens.css"), "utf8");
    const hex = (name) => tokens.match(new RegExp(`${name}:#([0-9A-Fa-f]{6})`))[1];
    const lum = (h) => {
      const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
        .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const ratio = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
    expect(ratio(hex("--partial"), hex("--surface-2"))).toBeLessThan(4.5);
    const row = readFileSync(join(import.meta.dirname, "SessionRow.svelte"), "utf8");
    const agenda = readFileSync(join(import.meta.dirname, "WeekAgenda.svelte"), "utf8");
    expect(row).toMatch(/\.row\.selected \.st\.partial, \.row\.selected \.st\.modified \{ color: var\(--ink-1\); \}/);
    expect(agenda).toMatch(/\.day\.today :global\(\.st\.partial\), \.day\.today :global\(\.st\.modified\) \{ color: var\(--ink-1\); \}/);
  });

  test("a done session whose time differs from the plan shows the time it took, the plan beside it", () => {
    const done = (actual) => ({ ...base, status: "modified", duration_min: 50,
                                execution: { deltas: [{ metric: "duration", planned_label: "50 min", actual_label: `${actual} min`,
                                                        planned: 50, actual }] } });
    const { body } = render(SessionRow, { props: { session: done(75) } });
    expect(body).toMatch(/<span class="amt[^"]*">1:15 h</);
    expect(body).toContain(">planned 50 min<");
    const same = render(SessionRow, { props: { session: done(50) } }).body;
    expect(same).toMatch(/<span class="amt[^"]*">50 min</);
    expect(same).not.toContain("planned 50 min");
  });

  test("its name says key in words, and its description is its day", () => {
    const { body } = render(SessionRow, { props: { session: { ...base, key: true }, dayId: "d-mon" } });
    expect(body).toContain('<span class="sr');
    expect(body).toContain(", Run, key session<");
    expect(body.match(/aria-describedby="([^"]+)"/)[1]).toBe("d-mon");
    expect(render(SessionRow, { props: { session: base } }).body).not.toContain("aria-describedby");
  });

  test("the session open beside the week is marked current", () => {
    expect(render(SessionRow, { props: { session: base, selected: true } }).body).toContain('aria-current="true"');
    expect(render(SessionRow, { props: { session: base } }).body).not.toContain("aria-current");
  });
});
