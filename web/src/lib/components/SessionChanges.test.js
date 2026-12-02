import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import SessionChanges from "./SessionChanges.svelte";
import { bare } from "../testing.js";

// The session's changes (plan-store package 1, PR D), a row of the record card: how many, the latest's
// day and author, and, folded, the latest reason (clamped to two lines by its style). Opened, newest
// first as the server sends them, each with its kind, who made it and when on the athlete's own day
// and clock, and the reason in full, as text. The newest three show; earlier ones fold behind one control.
// November 2026; the date carries its year only in another year than the viewer's.
const change = (n, extra = {}) => ({
  day: `2026-11-${String(n).padStart(2, "0")}`, time: "09:05", author: "Your Claude", kind: "changed",
  reason: `Reason ${n}`, ...extra,
});
const show = (changes) => bare(render(SessionChanges, { props: { changes } }).body);

describe("the session's changes", () => {
  it("lists each change with its kind, who, when and its reason, in the order given", () => {
    const body = show([change(18, { time: "13:00" }), change(17, { kind: "created", time: "00:30", reason: "First plan" })]);
    expect(body).toContain("2 changes to this session");
    const list = body.slice(body.indexOf('<ol class="list'));
    expect(list).toMatch(/Changed[\s\S]*Your Claude[\s\S]*Wed 18 Nov( 2026)?, 13:00[\s\S]*Reason 18[\s\S]*Created[\s\S]*Tue 17 Nov( 2026)?, 00:30[\s\S]*First plan/);
    expect(body).not.toContain("earlier change");
  });

  it("folded, says how many, the latest's day and author, and the latest reason, the list closed", () => {
    const body = show([change(18, { reason: "Moved for the pool's hours" }), change(17, { kind: "created", reason: "First plan" })]);
    expect(body).toMatch(/<button type="button" class="row[^"]*" aria-expanded="false" aria-controls="([^"]+)"/);
    expect(body).toMatch(/2 changes to this session<\/span> <span class="m[^"]*">Latest Wed 18 Nov( 2026)?, by Your Claude<\/span>/);
    expect(body).toMatch(/<p class="peek[^"]*">Moved for the pool's hours<\/p>/);
    const id = body.match(/class="row[^"]*" aria-expanded="false" aria-controls="([^"]+)"/)[1];
    expect(body).toMatch(new RegExp(`<div class="all[^"]*" id="${id}" hidden=""`));
    // One change: no "Latest", the count in the singular; a latest change without a reason, no peek.
    const one = show([change(17, { kind: "created", author: "Other source", reason: "" })]);
    expect(one).toMatch(/1 change to this session<\/span> <span class="m[^"]*">Tue 17 Nov( 2026)?, by Other source<\/span>/);
    expect(one).not.toContain('class="peek');
  });

  it("renders nothing when the session has no changes, and one change alone", () => {
    expect(show([]).trim()).toBe("");
    expect(show(null).trim()).toBe("");
    const one = show([change(17, { kind: "created", author: "Other source", reason: "seed" })]);
    expect(one.match(/<li class="change/g)).toHaveLength(1);
    expect(one).toMatch(/Created[\s\S]*Other source[\s\S]*seed/);
  });

  it("shows the newest three and folds the rest behind one closed control", () => {
    const body = show(Array.from({ length: 30 }, (_, i) => change(30 - i)));
    expect(body.match(/<li class="change/g)).toHaveLength(30);
    expect(body).toMatch(/<button type="button" class="fold[^"]*" aria-expanded="false" aria-controls="([^"]+)"[^>]*>\s*<span>27 earlier changes<\/span>/);
    const id = body.match(/class="fold[^"]*" aria-expanded="false" aria-controls="([^"]+)"/)[1];
    expect(body).toMatch(new RegExp(`<ol class="list[^"]*" id="${id}" hidden=""`));
    // The newest three sit before the fold, the 27 after it.
    const [before, after] = body.split("earlier changes</span>");
    expect(before.match(/<li class="change/g)).toHaveLength(3);
    expect(after.match(/<li class="change/g)).toHaveLength(27);
    expect(show([1, 2, 3, 4].map((n) => change(n)))).toContain("<span>1 earlier change</span>");
  });

  it("sets each author label as one part of the line, so a line breaks between parts, never inside one", () => {
    for (const author of ["Your Claude", "Another assistant", "Earlier in-app coach", "By hand", "Other source"]) {
      const body = show([change(30, { kind: "removed", author })]);
      expect(body).toMatch(new RegExp(`Removed</span><span class="p[^"]*">[\\s\\S]*?${author}</span>`));
    }
  });

  it("names a restore, and gives a change without a reason no reason line", () => {
    const body = show([change(18, { kind: "restored", reason: "Back in the plan" }), change(17, { kind: "removed", reason: "" })]);
    expect(body).toMatch(/Restored[\s\S]*Back in the plan[\s\S]*Removed/);
    expect(body.match(/class="reason/g)).toHaveLength(1);
  });

  it("keeps a long reason whole", () => {
    const long = "Moved to Thursday because the pool is closed on Tuesday; ".repeat(12).trim();
    expect(show([change(17, { reason: long })])).toContain(long);
  });

  it("shows markup in a reason as text, never as markup", () => {
    const body = show([change(17, { reason: "<b>x</b><img src=x onerror=alert(1)>" })]);
    expect(body).toContain("&lt;b>x&lt;/b>&lt;img src=x onerror=alert(1)>");
    expect(body).not.toContain("<b>x</b>");
    expect(body).not.toContain("<img");
  });
});
