import { describe, test, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import SessionRow from "./SessionRow.svelte";
import { bare, markup } from "../testing.js";

const base = { id: "s_1", sport: "run", title: "Easy Run", status: "planned", duration_min: 40 };

// m003 UX-009: the done state by a mark and a word, never colour alone; the duration with its unit.
describe("SessionRow state", () => {
  test("a done session says Done and how closely it followed the plan", () => {
    const session = { ...base, status: "completed", execution: { adherence_verdict: "as_prescribed" } };
    const body = markup(SessionRow, { session });
    expect(body).toMatch(/class="mark done[ "]/);
    expect(body).toContain("Done");
    expect(body).toContain("As planned");
  });

  // DESIGN.md principle 3: planned says nothing, the date already does (the design critic of
  // 2026-12-03 found "Planned" the heaviest word on seven rows of a week); nor does today's, which its
  // band says ("To do" stood on today's rows alone, the design audit of 2026-12-03).
  test("missed has its word; a planned session's line and today's say no state", () => {
    expect(markup(SessionRow, { session: { ...base, status: "missed" } })).toContain("Missed");
    for (const status of ["planned", "today"]) {
      const body = markup(SessionRow, { session: { ...base, status } });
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
    const planned = markup(SessionRow, { session: { ...base, duration_min: 90, key: true, estimated_distance_label: "18 km" } });
    expect(figs(planned)).toEqual(["1:30 h", "≈ 18 km", "Key"]);
    expect(bare(planned)).toMatch(/<\/span><\/span>\s*<svg class="go/);
    const covered = { metric: "distance", label: "Distance", planned_label: "18 km", actual_label: "17.6 km" };
    const done = markup(SessionRow, { session: { ...base, status: "completed", duration_min: 90, key: true,
      execution: { adherence_verdict: "as_prescribed", deltas: [covered] } } });
    expect(figs(done)).toEqual(["1:30 h", "17.6 km", "Key", "As planned"]);
    expect(bare(done)).toMatch(/<\/span>\s*<span class="st done[^"]*">.*Done<\/span><\/span><\/span>\s*<svg class="go/s);
  });

  test("the sport is said in words, and a key session says Key in its line", () => {
    const body = markup(SessionRow, { session: { ...base, duration_min: 90, key: true } });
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
    const absBody = markup(SessionRow, { session: session(abs) });
    expect(meta(absBody)).toContain(">245 W<");
    expect(absBody).not.toContain("amtcol");
    const rel = { of: "ftp", relative: "98% FTP", is_relative: true, value: null, unit: null };
    expect(meta(markup(SessionRow, { session: session(rel) }))).toContain(">98% FTP<");
    // The distance and the target are whole items apart, so the line drops one rather than cutting a
    // figure ("4:47–5:07 …", "≈ 8.…" on the critic's capture); the distance comes first, as the time's
    // second figure (DESIGN.md, Rows: time · distance · load).
    const far = { ...session(abs), estimated_distance_label: "30 km" };
    expect([...meta(bare(markup(SessionRow, { session: far })))
      .matchAll(/<span class="(?:fact|dist)[^"]*">([^<]*)<\/span>/g)].map((m) => m[1])).toEqual(["≈ 30 km", "245 W"]);
  });

  // The round-1 hard fail (UX-014): on the panel colour, the partial word (--partial) falls just under
  // 4.5:1 (the harness's ui-token-contrast holds the pair as a mark only, tokens.pairs.json). Wherever a
  // row sits on the panel (today's band), that word takes ink and only the mark keeps the colour (the
  // grid's selected tile does the same, in GridTile.svelte).
  test("on the panel colour, the words that miss 4.5:1 there take ink", () => {
    const agenda = readFileSync(join(import.meta.dirname, "WeekAgenda.svelte"), "utf8");
    expect(agenda).toMatch(/\.day\.today :global\(\.st\.partial\), \.day\.today :global\(\.st\.modified\) \{ color: var\(--ink-1\); \}/);
  });

  test("a done session whose time differs from the plan shows the time it took, the plan beside it", () => {
    const done = (actual) => ({ ...base, status: "modified", duration_min: 50,
                                execution: { deltas: [{ metric: "duration", planned_label: "50 min", actual_label: `${actual} min`,
                                                        planned: 50, actual }] } });
    const body = markup(SessionRow, { session: done(75) });
    expect(body).toMatch(/<span class="amt[^"]*">1:15 h</);
    expect(body).toContain(">planned 50 min<");
    const same = markup(SessionRow, { session: done(50) });
    expect(same).toMatch(/<span class="amt[^"]*">50 min</);
    expect(same).not.toContain("planned 50 min");
  });

  test("its name says key in words, and its description is its day", () => {
    const body = markup(SessionRow, { session: { ...base, key: true }, dayId: "d-mon" });
    expect(body).toContain('<span class="sr');
    expect(body).toContain(", Run, key session<");
    expect(body.match(/aria-describedby="([^"]+)"/)[1]).toBe("d-mon");
    expect(markup(SessionRow, { session: base })).not.toContain("aria-describedby");
  });

  // The exercises stood in the title, where a phone cut every one of them off, and a session done in part said
  // only "Partial" (the phone review of 2026-12-27).
  test("a strength session's title is its name, and its line ends in what it holds", () => {
    const session = { ...base, sport: "strength", title: "Strength A - squat, bench and pull-ups (28 min)", duration_min: 28 };
    const planned = bare(markup(SessionRow, { session }));
    expect(planned).toMatch(/<span class="tt[^"]*">Strength A<\/span>/);
    expect(planned).toMatch(/28 min<\/span>.*<span class="holds[^"]*">Squat, bench and pull-ups<\/span>/s);
    const partial = bare(markup(SessionRow, { session: { ...session, status: "partial",
      execution: { strength: { required_set_count: 8, required_logged_count: 5 } } } }));
    expect(partial).toMatch(/<span class="vd[^"]*">5 of 8 sets<\/span>/);
    expect(partial).toContain("Partial");
  });
});
