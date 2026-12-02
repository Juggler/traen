// The redesign's shared components (m003 TASK-009), server-rendered: what each one says and
// marks. Effects do not run here, so measured contour lines are absent; the gallery shows them.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";
import { createRawSnippet } from "svelte";
import { render } from "svelte/server";

import { EASY_RUN, MOBILITY, OPEN_RUN, SWEET_SPOT, SWIM_WITHOUT_CSS } from "../fixtures/sessions.js";
import { photoFor } from "../photos.js";
import { bare } from "../testing.js";
import FigureBlock from "./FigureBlock.svelte";
import IntensityProfile from "./IntensityProfile.svelte";
import Parts from "./Parts.svelte";
import SegmentedControl from "./SegmentedControl.svelte";
import SessionHero from "./SessionHero.svelte";
import SetDots from "./SetDots.svelte";

const html = (Component, props) => render(Component, { props }).body;
const dom = (Component, props) => new JSDOM(html(Component, props)).window.document;
const text = (markup) => markup.replace(/<!--.*?-->/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

/** A component's stylesheet, comments out. */
const styles = (name) =>
  (readFileSync(join(import.meta.dirname, `${name}.svelte`), "utf8").match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "")
    .replace(/\/\*[\s\S]*?\*\//g, "");
/** The declarations of the first rule whose selector list is exactly `selector`. */
const rule = (name, selector) => {
  const at = styles(name).match(new RegExp(`(?:^|[}\\s])${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\{([^}]*)\\}`));
  return at?.[1] ?? "";
};

describe("IntensityProfile (FEAT-005, UX-006)", () => {
  it("names every step, the main effort's target and the threshold for a screen reader", () => {
    const out = text(html(IntensityProfile, { steps: EASY_RUN.structure.steps, threshold: "Threshold pace 4:30 /km" }));
    expect(out).toContain(
      "Intensity profile: 8 min warm-up, 32 min steady run at 5:07–5:46 /km (Z2), 5 min cool-down. Threshold 4:30 /km",
    );
  });

  it("draws the threshold as a line behind the bars and names it in the key above them, never on a bar", () => {
    const doc = dom(IntensityProfile, { steps: SWEET_SPOT.structure.steps, threshold: "FTP 250 W" });
    const bars = doc.querySelector(".bars");
    expect(bars.textContent.trim()).toBe(""); // no words inside the drawing
    expect(bars.firstElementChild.classList.contains("thr")).toBe(true); // drawn first: every segment covers it
    const key = doc.querySelector(".key");
    expect(key.textContent).toContain("FTP 250 W");
    expect(key.compareDocumentPosition(bars) & doc.defaultView.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // Positioned, so the screen-reader caption cannot stretch the page.
    expect(rule("IntensityProfile", ".profile")).toContain("position: relative");
  });

  it("keys the hatching of a step without a target in words", () => {
    expect(text(html(IntensityProfile, { steps: EASY_RUN.structure.steps }))).toContain("No target");
    expect(text(html(IntensityProfile, { steps: SWEET_SPOT.structure.steps }))).not.toContain("No target");
  });

  it("reads a repeated block as its set, with the recovery", () => {
    expect(text(html(IntensityProfile, { steps: SWEET_SPOT.structure.steps }))).toContain("3 × 10 min / 5 min Main set");
  });

  // "3 × 10 min" in the card's main-set row, again under its bars and again in the table said the
  // main set three times (the design critic of 2026-12-02): the stated step's mark keeps no figure.
  it("leaves the figure the card's main-set row states off its mark, and keeps it for a screen reader", () => {
    const doc = dom(IntensityProfile, { steps: SWEET_SPOT.structure.steps, named: false, stated: 1 });
    const shown = [...doc.querySelectorAll(".lbl b")].map((b) => b.textContent);
    expect(shown).toEqual(["10 min", "10 min"]);
    expect(doc.querySelector(".lbl:last-child").classList.contains("end")).toBe(true);
    expect(doc.querySelector("figcaption").textContent).toContain("3 × 10 min main set");
    // The session's last step stated: no figure goes flush right in its place.
    const last = [...dom(IntensityProfile, { steps: SWEET_SPOT.structure.steps.slice(0, 2), named: false, stated: 1 })
      .querySelectorAll(".lbl")];
    expect(last.map((l) => l.querySelector("b").textContent)).toEqual(["10 min"]);
    expect(last[0].classList.contains("end")).toBe(false);
  });

  it("marks a step without a duration, and a session without a profile, in words", () => {
    expect(text(html(IntensityProfile, { steps: OPEN_RUN.structure.steps }))).toContain("Open Run by feel");
    const strength = text(html(IntensityProfile, { steps: [], unresolved: MOBILITY.structure.profile_unresolved }));
    expect(strength).toBe("Strength is counted in sets and reps, so it has no intensity profile.");
  });

  it("lays a swim without CSS out by distance, says so once in the key, labels each by its distance, and draws it low", () => {
    const doc = dom(IntensityProfile, { steps: SWIM_WITHOUT_CSS.structure.steps, sport: "swim" });
    const key = doc.querySelector(".key");
    // Plain words (UI review 2026-12-02): what the widths are; why there is no time is the card's to say.
    expect(key.textContent.match(/Bar widths show distance/g)).toHaveLength(1);
    expect(key.textContent).not.toContain("CSS");
    const labelled = [...doc.querySelectorAll(".lbl")].map((l) => text(l.innerHTML));
    expect(labelled).toEqual(["300 m Warm-up", "4 × 300 m Main set", "300 m Cool-down"]);
    expect(doc.querySelector(".labels").textContent).not.toContain("by distance");
    // A flat strip at the no-target height keeps that height and loses the empty headroom above it.
    expect(doc.querySelectorAll(".seg")).toHaveLength(6);
    expect(doc.querySelector(".bars").getAttribute("style")).toMatch(/height:\s*24px/);
    expect([...doc.querySelectorAll(".seg")].every((s) => /height:\s*100%/.test(s.getAttribute("style")))).toBe(true);
    // An open step is keyed the same way, once, beside the hatching of the steps without a target.
    const open = dom(IntensityProfile, { steps: OPEN_RUN.structure.steps }).querySelector(".key").textContent;
    expect(open.match(/No duration/g)).toHaveLength(1);
    expect(open).toContain("No target");
  });
});

describe("IntensityProfile without the threshold (FEAT-004, UX-006)", () => {
  // The sweet-spot ride for an athlete with no FTP yet: every target relative, no intensity.
  const rel = (step) => step.kind === "group" ? { ...step, children: step.children.map(rel) }
    : { ...step, profile: { ...step.profile, intensity: null },
        intensity_target: step.intensity_target && { of: "ftp", relative: step.intensity_target.relative, is_relative: true,
                                                     value: null, unit: null, threshold: null } };
  it("dots every step without its threshold, the main work's in ink, and keys them with dots", () => {
    const doc = dom(IntensityProfile, { steps: SWEET_SPOT.structure.steps.map(rel), sport: "bike" });
    const main = [...doc.querySelectorAll(".seg.main")];
    expect(main.length).toBeGreaterThan(0);
    expect(main.every((s) => s.classList.contains("missing"))).toBe(true);
    expect(doc.querySelector(".key .swatch.dots").parentElement.textContent).toBe("No FTP yet");
    expect(doc.querySelector(".key .swatch.ink")).toBe(null);
    expect(rule("IntensityProfile", ".seg.main.missing")).toContain("var(--ink-2)");
    // With the FTP, the main work is solid ink and nothing is dotted.
    const resolved = dom(IntensityProfile, { steps: SWEET_SPOT.structure.steps, sport: "bike" });
    expect(resolved.querySelector(".seg.missing")).toBe(null);
  });
});

describe("Parts (UX-002, UX-017)", () => {
  it("sets each part whole, its separator drawn, and reads commas between them", () => {
    const out = html(Parts, { parts: ["Wed 7 Oct", "Swim", null, "Key session"] });
    const doc = new JSDOM(out).window.document;
    expect([...doc.querySelectorAll(".p")].map((p) => p.textContent)).toEqual(["Wed 7 Oct", ", Swim", ", Key session"]);
    expect(rule("Parts", ".p::before")).toContain("content");
  });
});

describe("FigureBlock (UX-003)", () => {
  it("sets the number with its unit beside it and its meaning under it", () => {
    const out = html(FigureBlock, { value: "5:07–5:46", unit: "/km", caption: "Steady run · Z2" });
    expect(bare(out)).toMatch(/class="nv[^"]*">5:07–5:46<\/span><span class="unit[^"]*">\/km<\/span>/);
    expect(text(out)).toBe("5:07–5:46 /km Steady run · Z2");
  });

  it("sets the figures' digits tabular after the font shorthand, which would reset them", () => {
    const nv = rule("FigureBlock", ".nv");
    expect(nv.indexOf("font-variant-numeric: tabular-nums")).toBeGreaterThan(nv.indexOf("font:"));
  });
});

describe("SessionHero, the opened session's card (UX-003, UX-004, TASK-011)", () => {
  const photo = photoFor({ key: EASY_RUN.id, sport: "run", workoutType: "easy" });
  const snippet = (markup) => createRawSnippet(() => ({ render: () => markup }));
  const card = (props) => html(SessionHero, {
    session: EASY_RUN, photo, eyebrow: ["Sat 3 Oct", "Run"], figures: snippet("<span>45 min Duration</span>"), ...props,
  });

  it("puts the date line, the title, the status, the small print, the figures, the main set and the profile in that order", () => {
    // The small print sits beside the photo and the figures make one row below it (the design critic of 12-02).
    const out = text(card({ badge: snippet("<span>Partial</span>"), details: ["Difficulty 3/10"],
                            lead: snippet("<p>Main set 32 min</p>") }));
    const order = ["Sat 3 Oct", "Run", "Easy aerobic run", "Partial", "Difficulty 3/10", "45 min Duration", "Main set 32 min",
                   "Intensity profile:"];
    let at = -1;
    for (const part of order) {
      const next = out.indexOf(part, at + 1);
      expect(next, `"${part}" after position ${at} in: ${out}`).toBeGreaterThan(at);
      at = next;
    }
    expect(card()).not.toContain("<button");
  });

  // The bug (the design critic of 12-02): a done strength card said "Strength is counted in sets and reps,
  // so it has no intensity profile", a sentence about the system, under its exercise counts.
  it("leaves the profile out, unexplained, when there is nothing to draw", () => {
    const out = card({ session: MOBILITY });
    expect(out).not.toContain("intensity profile");
    expect(out).not.toContain('class="profile');
  });

  it("draws the main effort's threshold in the profile once it resolves", () => {
    expect(text(card({ session: SWEET_SPOT }))).toContain("FTP 250 W");
    const relative = structuredClone(EASY_RUN);
    relative.structure.steps[1].intensity_target = { of: "threshold_pace", relative: "Z2", is_relative: true,
                                                     value: null, unit: null, threshold: null };
    expect(text(card({ session: relative }))).not.toContain("Threshold");
  });

  it("shows the photo with its described alt text, and keeps its silhouette without one", () => {
    const withPhoto = card();
    expect(withPhoto).toContain('type="image/avif"');
    expect(withPhoto).toContain(`alt="${photo.alt}"`);
    expect(withPhoto).not.toContain('class="sweep');
    const without = card({ photo: null });
    expect(without).not.toContain("<picture");
    expect(without).toMatch(/class="sweep/);
    // The corner, photo or sweep, comes first and floats, the text flowing round its curve (UI review
    // 2026-12-02: a long title ran down a narrow column beside the photo).
    expect(withPhoto.indexOf('class="photo')).toBeLessThan(withPhoto.indexOf('class="text'));
    expect(without.indexOf('class="sweep')).toBeLessThan(without.indexOf('class="text'));
    for (const corner of [".photo", ".sweep"]) {
      expect(rule("SessionHero", corner)).toMatch(/float:\s*right/);
      expect(rule("SessionHero", corner)).toMatch(/shape-outside:\s*ellipse\(100% 100% at 100% 0%\)/);
    }
    // The figures run inline, side by side wherever the curve leaves them room.
    expect(rule("SessionHero", ".figs :global(.fig)")).toMatch(/display:\s*inline-flex/);
    // At most half the column, so a long caption wraps beside the curve (layout: test_screen_floor.py).
    expect(rule("SessionHero", ".figs :global(.fig)")).toMatch(/max-width:\s*50%/);
    // A display title's word space is the token's ("Easy run" read as "Easyrun").
    expect(rule("SessionHero", ".title")).toContain("word-spacing: var(--display-word-space)");
  });

  it("keeps two figures beside the curve under a title of one line, so no blank band stands above them", () => {
    // The open list of 12-02: "CSS swim" ended well above the photo's foot, and two figures started below it.
    // A shorter photo closed the band only by changing the card's shape (the design critic of round 8).
    const hero = (title) => card({ session: { ...EASY_RUN, title } }).match(/<article class="([^"]*)"/)[1];
    expect(hero("CSS swim")).toMatch(/\bshort\b/);
    expect(hero("Easy aerobic run along the coast path")).not.toMatch(/\bshort\b/);
    expect(rule("SessionHero", ".short .figs:has(> :global(.fig + .fig))")).toMatch(/clear:\s*none/);
    expect(rule("SessionHero", ".figs:has(> :global(.fig + .fig))")).toMatch(/clear:\s*right/);
  });

  it("draws no profile that would only repeat the session's one step, and keeps only its figures", () => {
    const single = structuredClone(EASY_RUN);
    single.structure.steps = [{ ...single.structure.steps[0], name: "Easy run", intensity_target: null }];
    expect(card({ session: single })).not.toContain('class="profile');
    expect(card()).toContain('class="profile');
    // The step list under the card names each step and its target, so the card's profile keeps each step's
    // figure under its mark and drops the names and the target (the design critics of 12-02: the structure
    // was said three times, and a bare strip lost its minutes); a screen reader still hears every name.
    const doc = new JSDOM(card({ lead: snippet("<p>Main set 32 min</p>") })).window.document;
    const labels = doc.querySelector(".labels");
    expect(labels.classList.contains("figures")).toBe(true);
    expect(labels.classList.contains("tight")).toBe(true); // `.tight .nm` hides the names
    expect([...labels.querySelectorAll(".lbl b")].map((b) => b.textContent)).toEqual(["8 min", "32 min", "5 min"]);
    expect(labels.querySelector(".tv")).toBeNull();
    expect(doc.querySelector("figcaption.sr").textContent).toMatch(/^Intensity profile: [^.]*steady run/);
  });
});

describe("SetDots (the strength log's dots)", () => {
  it("draws each set in its outcome's one tone and names the outcome in words", () => {
    const doc = dom(SetDots, { outcomes: ["on_target", "adjusted", "skipped", "pending", "extra"], label: "3 of 5 sets logged" });
    const dots = [...doc.querySelectorAll(".dots i")];
    expect(dots.map((d) => d.getAttribute("style"))).toEqual(["background:var(--done)", "background:var(--partial)",
      "background:var(--missed)", "background:var(--pending-bar)", "background:var(--ink-3)"]);
    expect(dots.map((d) => d.getAttribute("title"))).toEqual(["Set 1: on target", "Set 2: adjusted", "Set 3: skipped",
      "Set 4: pending", "Set 5: extra"]);
    expect(doc.querySelector(".dots").getAttribute("aria-label")).toBe("3 of 5 sets logged");
  });
});

// Button's own tests are in Button.test.js.
describe("SegmentedControl (UX-014)", () => {
  it("is one radio group with the selected option checked, edged and bold", () => {
    const out = html(SegmentedControl, { label: "Chart", value: "hours", options: [{ id: "load", label: "Load" }, { id: "hours", label: "Hours" }] });
    expect(out).toContain('role="radiogroup"');
    expect(out).toMatch(/aria-checked="true"[^>]*>\s*<span[^>]*>Hours/);
    expect(out).toMatch(/aria-checked="false"[^>]*>\s*<span[^>]*>Load/);
    const on = rule("SegmentedControl", "button.on");
    expect(on).toContain("inset 0 0 0 1.5px var(--border-control)");
    expect(on).toContain("font-weight: 700");
  });
});
