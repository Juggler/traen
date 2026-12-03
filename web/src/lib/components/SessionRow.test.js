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
  // 2026-12-03 found "Planned" the heaviest word on seven rows of a week).
  test("missed and today each have their word; a planned session's line says no state", () => {
    expect(render(SessionRow, { props: { session: { ...base, status: "missed" } } }).body).toContain("Missed");
    expect(render(SessionRow, { props: { session: { ...base, status: "today" } } }).body).toContain("To do");
    const planned = render(SessionRow, { props: { session: base } }).body;
    expect(planned).not.toContain("Planned");
    expect(planned).not.toContain('class="mark');
  });

  test("the duration carries its unit, the sport is said in words, and a key session says Key in its line", () => {
    const { body } = render(SessionRow, { props: { session: { ...base, duration_min: 90, key: true } } });
    expect(body).toMatch(/>1:30<\/span><span class="au[^"]*">h</);
    expect(body).toContain('<span class="sr');
    expect(body).toContain(", Run, key session<");
    expect(body).toMatch(/<span class="key[^"]*" aria-hidden="true">Key<\/span>/);
    expect(body).not.toContain('class="tag'); // Key is a word, never a chip
  });

  // The design audit of 2026-12-03: the target sat in a right-hand column under the time, and a pace
  // wider than that column ran over the state word beside it ("Ru4:47–5:07 /km") and squeezed the
  // title to a word. It now sits in the meta line, which cuts it short; the right holds the time alone.
  test("the main target sits in the line under the title, absolute where the threshold is known", () => {
    const step = (target) => ({ kind: "work", intent: "work", name: "Steady", measure: "30 min", intensity_target: target,
                                profile: { duration_s: 1800, intensity: 0.8 } });
    const session = (target) => ({ ...base, structure: { kind: "endurance", steps: [step(target)] } });
    const meta = (body) => bare(body).match(/<span class="meta[^"]*">(.*?)<\/span><\/span>\s*<span class="amt/s)?.[1] ?? "";
    const abs = { of: "ftp", relative: "98% FTP", is_relative: false, value: "245", unit: "W" };
    const absBody = render(SessionRow, { props: { session: session(abs) } }).body;
    expect(meta(absBody)).toContain(">245 W<");
    expect(absBody).not.toContain("amtcol");
    const rel = { of: "ftp", relative: "98% FTP", is_relative: true, value: null, unit: null };
    expect(meta(render(SessionRow, { props: { session: session(rel) } }).body)).toContain(">98% FTP<");
    // The target and the distance are whole items apart, so the line drops one rather than cutting a
    // figure ("4:47–5:07 …", "≈ 8.…" on the critic's capture).
    const far = { ...session(abs), estimated_distance_label: "30 km" };
    expect([...meta(bare(render(SessionRow, { props: { session: far } }).body))
      .matchAll(/<span class="fact[^"]*">([^<]*)<\/span>/g)].map((m) => m[1])).toEqual(["245 W", "≈ 30 km"]);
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

  test("a done session whose time differs from the plan shows the time it took, the plan under it", () => {
    const done = (actual) => ({ ...base, status: "modified", duration_min: 50,
                                execution: { deltas: [{ metric: "duration", planned_label: "50 min", actual_label: `${actual} min`,
                                                        planned: 50, actual }] } });
    const { body } = render(SessionRow, { props: { session: done(75) } });
    expect(body).toMatch(/>1:15<\/span><span class="au[^"]*">h</);
    expect(body).toContain(">planned 50 min<");
    const same = render(SessionRow, { props: { session: done(50) } }).body;
    expect(same).toMatch(/>50<\/span><span class="au[^"]*">min</);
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
