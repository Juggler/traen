import { describe, expect, it } from "vitest";

import { EASY_RUN, OPEN_RUN, SWEET_SPOT, SWIM_WITHOUT_CSS } from "./fixtures/sessions.js";
import { describe as describeProfile, heightOf, keyOf, labels, layout, mainSegment, NO_TARGET_HEIGHT, placeLabels, placeRow, repeatsTheStep, REST_SHARE, segmentsOf } from "./intensityProfile.js";
import { stepDuration } from "./durations.js";

const laid = (session) => layout(segmentsOf(session.structure.steps));
const lbls = (steps) => labels(steps, layout(segmentsOf(steps)));
const near = (a, b) => expect(Math.abs(a - b)).toBeLessThan(1e-9);

const watts = (value, relative) => ({ of: "ftp", relative, is_relative: false, value, unit: "W", threshold: "FTP 250 W" });
const step = (name, seconds, intensity, target = null, kind = "work", measure = null) => ({
  kind, name, measure, intensity_target: target, profile: { duration_s: seconds, intensity, unresolved: null },
  targets: [], equipment: [], children: [],
});
const group = (name, count, children) => ({ kind: "group", name, count, label: null, targets: [], equipment: [], children });
const warm = step("Warm-up", 600, 0.6, watts("150", "60% FTP"));
const cool = step("Cool-down", 600, 0.5, watts("125", "50% FTP"));
// A step the server could not time: a distance with no pace yet, by default, or an open step.
const untimed = (name, measure, reason = "distance_without_speed_anchor", intensity = null) => ({
  kind: "work", name, measure, intensity_target: null, profile: { duration_s: null, intensity, unresolved: reason },
  targets: [], equipment: [], children: [],
});

describe("the intensity profile's geometry (m003 FEAT-005, UX-006)", () => {
  it("reads a block whose recoveries are easy work steps as its set, with the recovery", () => {
    const work = (n) => ({ ...step(`Work ${n}`, 600, 0.98, watts("245", "98% FTP")), intent: "work" });
    const rec = { ...step("Recovery", 300, 0.52, watts("130", "52% FTP")), intent: "recovery" };
    const ride = [warm, group("Main set", null, [work(1), rec, work(2), rec, work(3)]), cool];
    expect(lbls(ride)[1].value).toBe("3 × 10 min / 5 min");
    // Only the efforts are the main work: the recoveries are drawn as the easy work they are.
    expect(layout(segmentsOf(ride)).map((s) => s.tone)).toEqual(["work", "main", "work", "main", "work", "main", "work"]);
  });

  it("sizes the easy run 8, 32 and 5 minutes, with the steady run as the main work", () => {
    const segs = laid(EASY_RUN);
    expect(segs.map((s) => s.seconds)).toEqual([480, 1920, 300]);
    near(segs[0].width, 8 / 45);
    near(segs[1].width, 32 / 45);
    near(segs[2].width, 5 / 45);
    expect(segs.map((s) => s.tone)).toEqual(["no-target", "main", "no-target"]);
    near(segs[1].height, heightOf(0.83));
  });

  it("draws a step without a target low and marked, never at an invented height", () => {
    const segs = laid(EASY_RUN);
    expect(segs[0].height).toBe(NO_TARGET_HEIGHT);
    expect(segs[0].intensity).toBeNull();
  });

  it("repeats a block's efforts and marks every effort of the main set", () => {
    const segs = laid(SWEET_SPOT);
    expect(segs.map((s) => s.seconds)).toEqual([600, 600, 300, 600, 300, 600, 600]);
    expect(segs.map((s) => s.tone)).toEqual(["work", "main", "rest", "main", "rest", "main", "work"]);
    near(segs.reduce((t, s) => t + s.width, 0), 1);
  });

  it("records the group each segment sits in: its name and its repeat count", () => {
    const segs = segmentsOf([warm, group("Main set", 3, [step("Work", 600, 0.98, watts("245", "98% FTP")),
      step("Recovery", 300, 0.52, null, "rest")]), cool]);
    expect(segs.map((s) => s.group)).toEqual([null, ...Array(6).fill({ name: "Main set", count: 3 }), null]);
    // A repeat with no name of its own belongs to the named block around it.
    const nested = segmentsOf([group("Main set", null, [group("", 2, [step("Work", 300, 1.05)]), step("Float", 300, 0.7)])]);
    expect(nested.map((s) => s.group)).toEqual([
      { name: "Main set", count: 2 }, { name: "Main set", count: 2 }, { name: "Main set", count: 1 },
    ]);
  });

  it("labels each step once: its duration, or its set with the recovery, and its name", () => {
    expect(lbls(SWEET_SPOT.structure.steps).map((l) => `${l.value} ${l.name}`))
      .toEqual(["10 min Warm-up", "3 × 10 min / 5 min Main set", "10 min Cool-down"]);
    // A repeat count reads the same as efforts written one by one.
    const repeat = [warm, group("Main set", 3, [step("Work", 600, 0.98, watts("245", "98% FTP")),
      step("Recovery", 300, 0.52, null, "rest")]), cool];
    expect(lbls(repeat)[1].value).toBe("3 × 10 min / 5 min");
  });

  it("leaves the recovery out when the recoveries differ, and its total when the efforts do", () => {
    const uneven = [group("Main set", null, [step("Work", 600, 0.98), step("Recovery", 120, 0.5, null, "rest"),
      step("Work", 600, 0.98), step("Recovery", 240, 0.5, null, "rest"), step("Work", 600, 0.98)])];
    expect(lbls(uneven)[0].value).toBe("3 × 10 min");
    const pyramid = [group("Pyramid", null, [step("Work", 120, 1.05), step("Work", 240, 1.0), step("Work", 360, 0.95)])];
    expect(lbls(pyramid)[0].value).toBe("12 min");
  });

  it("writes a duration under a minute in seconds", () => {
    expect([stepDuration(20), stepDuration(45), stepDuration(90), stepDuration(600)]).toEqual(["20 s", "45 s", "1:30 min", "10 min"]);
    const strides = [group("Strides", 6, [step("Stride", 20, 1.15), step("Walk back", 40, 0.4, null, "rest")])];
    expect(lbls(strides)[0].value).toBe("6 × 20 s / 40 s");
  });

  it("says each step, the main effort's target and a set's recoveries to a screen reader", () => {
    expect(describeProfile(lbls(EASY_RUN.structure.steps)))
      .toBe("8 min warm-up, 32 min steady run at 5:07–5:46 /km (Z2), 5 min cool-down");
    expect(describeProfile(lbls(SWEET_SPOT.structure.steps)))
      .toBe("10 min warm-up, 3 × 10 min main set at 245 W (98% FTP) with 5 min recoveries, 10 min cool-down");
    // A name that starts with capitals keeps them.
    expect(describeProfile(lbls([step("FTP test", 1200, null)]))).toBe("20 min FTP test");
  });

  it("names the main effort by its set, never by one rep of it", () => {
    expect(mainSegment(SWEET_SPOT.structure.steps).label).toBe("Main set · 3 × 10 min");
    expect(mainSegment(SWEET_SPOT.structure.steps).target.relative).toBe("98% FTP");
    expect(mainSegment(EASY_RUN.structure.steps).label).toBe("Steady run");
    // A distance rep keeps the distance the plan wrote.
    const pace = { of: "threshold_pace", relative: "Z5", is_relative: false, value: "3:50", unit: "/km", threshold: "Threshold pace 4:30 /km" };
    const track = [group("Main set", 6, [step("Rep", 190, 1.05, pace, "work", "800 m"), step("Jog", 90, 0.5, null, "rest")])];
    expect(mainSegment(track).label).toBe("Main set · 6 × 800 m");
    // Two blocks of the same efforts count together; a single effort in a group is named with its length.
    const ss = watts("245", "98% FTP");
    const sets = [group("Main set", null, [group("", 2, [step("Work", 600, 0.98, ss)]), step("Set rest", 600, 0.5, null, "rest"),
      group("", 2, [step("Work", 600, 0.98, ss)])])];
    expect(mainSegment(sets).label).toBe("Main set · 4 × 10 min");
    const single = [group("Main set", null, [step("Threshold", 1200, 1.0, watts("250", "100% FTP")),
      step("Tempo", 600, 0.88, watts("220", "88% FTP"))])];
    expect(mainSegment(single).label).toBe("Main set · 20 min");
  });

  it("still finds the main effort when no threshold is set and every target is relative", () => {
    // The server sends no intensity for a relative target (FEAT-004: no threshold, no number).
    const rel = (relative) => ({ of: "ftp", relative, is_relative: true, value: null, unit: null, threshold: null });
    const steps = [{ ...step("Warm-up", 600, null, rel("60% FTP")), intent: "warmup" },
      group("Main set", 3, [step("Work", 600, null, rel("98% FTP")), step("Recovery", 300, null, null, "rest")]),
      { ...step("Cool-down", 300, null, rel("50% FTP")), intent: "cooldown" }];
    const main = mainSegment(steps);
    expect(main.label).toBe("Main set · 3 × 10 min");
    expect(main.target.relative).toBe("98% FTP");
  });

  it("gives a step without a duration a fixed share, outlined and named, and scales the rest", () => {
    const segs = laid(OPEN_RUN);
    expect(segs[1].tone).toBe("unresolved");
    expect(segs[1].word).toBe("No duration"); // what the key says for it
    near(segs[1].width, 0.1);
    near(segs[0].width + segs[2].width, 0.9);
    expect(labels(OPEN_RUN.structure.steps, segs)[1].value).toBe("Open");
  });

  it("lays a swim without CSS out by its distances, and labels each by its distance", () => {
    const segs = layout(segmentsOf(SWIM_WITHOUT_CSS.structure.steps), { sport: "swim" });
    // 300 m, 4 × 300 m and 300 m: six equal widths, each a sixth of the row, none outlined.
    expect(segs.every((s) => s.basis === "distance" && s.tone === "no-target")).toBe(true);
    segs.forEach((s) => near(s.width, 1 / 6));
    near(segs.reduce((t, s) => t + s.width, 0), 1);
    // The key says plainly that the bars' widths are distances; why there is no time is the card's to say.
    expect(keyOf(segs).map((k) => k.word)).toEqual(["No target", "Bar widths show distance"]);
    expect(labels(SWIM_WITHOUT_CSS.structure.steps, segs).map((l) => `${l.value} ${l.name}`))
      .toEqual(["300 m Warm-up", "4 × 300 m Main set", "300 m Cool-down"]);
    expect(describeProfile(lbls(SWIM_WITHOUT_CSS.structure.steps))).toBe("300 m warm-up, 4 × 300 m main set, 300 m cool-down");
  });

  it("reads a set without durations as resolved sets read: its count, its distance and its recovery", () => {
    // The rests keep their time when the swims have none (the server's swim without CSS).
    const swim = [untimed("Warm-up", "300 m"),
      group("Main set", 8, [untimed("Hold CSS plus five", "100 m"), step("Rest", 20, null, null, "rest", "20 s")]),
      untimed("Cool-down", "1,500 m")];
    expect(lbls(swim).map((l) => l.value)).toEqual(["300 m", "8 × 100 m / 20 s", "1,500 m"]);
    expect(describeProfile(lbls(swim))).toBe("300 m warm-up, 8 × 100 m main set with 20 s recoveries, 1,500 m cool-down");
    // Distances that differ read as the set's total, as the server writes it; an open step as open.
    const pyramid = { ...group("Pyramid", null, [untimed("Up", "100 m"), untimed("Top", "200 m"), untimed("Down", "100 m")]),
                      set_total: "400 m" };
    expect(lbls([pyramid])[0].value).toBe("400 m");
    expect(lbls([untimed("Climb", "to the top of the hill", "open_step")])[0].value).toBe("Open");
  });

  it("labels a timed swim in the plan's own distances, as the structure table does", () => {
    // With CSS every swim is timed, and still reads as the distance the plan wrote, never "8.5 min".
    const css = { of: "css", relative: "CSS +5 s/100 m", is_relative: false, value: "1:55", unit: "/100 m" };
    const swim = [step("Warm-up", 510, null, null, "work", "300 m"),
      group("Drills", 6, [step("Catch-up drill", 84, null, null, "work", "50 m")]),
      group("Main set", 8, [step("Main rep", 115, 0.96, css, "work", "100 m"), step("Rest", 20, null, null, "rest", "20 s")]),
      step("Cool-down", 660, null, null, "work", "400 m")];
    expect(lbls(swim).map((l) => l.value)).toEqual(["300 m", "6 × 50 m", "8 × 100 m / 20 s", "400 m"]);
    // A timed step the plan wrote as a time keeps its time.
    expect(lbls([warm])[0].value).toBe("10 min");
  });

  it("places labels in one row when they fit, staggers them over two when not, and gives up past that", () => {
    expect(placeLabels([0, 0.5], [40, 40], 200)).toEqual([{ x: 0, row: 0 }, { x: 160, row: 0 }]);
    // Four labels of 90 px in 300 px: no single row, so odd ones drop to the second, each at its step.
    const two = placeLabels([0, 0.25, 0.5, 0.75], [90, 90, 90, 90], 300, { rows: 2 });
    expect(two.map((p) => p.row)).toEqual([0, 1, 0, 1]);
    expect(two[0].x).toBe(0);
    expect(two[3].x).toBe(210); // the last flush right
    expect(two[2].x).toBeGreaterThanOrEqual(two[0].x + 90 + 8);
    expect(placeLabels([0, 0.25, 0.5, 0.75], [90, 90, 90, 90], 300)).toBe(null); // one row only
    expect(placeLabels([0, 0.1, 0.2, 0.3], [160, 160, 160, 160], 300, { rows: 2 })).toBe(null);
    expect(placeRow([], [], 100, 8)).toEqual([]);
    // Without the session's last step among them, the last label stays at its own step's start.
    expect(placeLabels([0, 0.3], [40, 40], 200, { flushLast: false })).toEqual([{ x: 0, row: 0 }, { x: 60, row: 0 }]);
  });

  it("gives a swim without CSS its plan's distances, the rests fixed slivers, and names the missing CSS", () => {
    // The seeded technique swim: 300 m, 6 × 50 m drills, 8 × 100 m at CSS +5 s/100 m with 20 s
    // rests, 400 m. Only the rests have a time, so by time they would take the row.
    const css = { of: "css", relative: "CSS +5 s/100 m", is_relative: true, value: null, unit: null, threshold: null };
    const swim = [untimed("Warm-up", "300 m"), group("Drills", 6, [untimed("Catch-up drill", "50 m")]),
      group("Main set", 8, [{ ...untimed("Main rep", "100 m"), intensity_target: css }, step("Rest", 20, null, null, "rest", "20 s")]),
      untimed("Cool-down", "400 m")];
    const segs = layout(segmentsOf(swim), { sport: "swim" });
    const rests = segs.filter((s) => s.kind === "rest");
    expect(rests).toHaveLength(8);
    near(rests.reduce((t, s) => t + s.width, 0), REST_SHARE);
    rests.forEach((s) => near(s.width, REST_SHARE / 8));
    // The swims share the rest of the row by their metres: 300 of 1,800 for the warm-up.
    const rest = 1 - REST_SHARE;
    near(segs[0].width, rest * (300 / 1800));
    near(segs.filter((s) => s.top === 2 && s.kind === "work").reduce((t, s) => t + s.width, 0), rest * (800 / 1800));
    // The main set is marked as the main work, flat, and keyed by the threshold it is missing.
    const reps = segs.filter((s) => s.top === 2 && s.kind === "work");
    expect(reps.every((s) => s.tone === "main" && s.missing && s.word === "No current CSS test" && s.height === NO_TARGET_HEIGHT))
      .toBe(true);
    // The key dots the missing threshold, as on every sport, though only the main work lacks it.
    expect(keyOf(segs)).toEqual([
      { swatch: "hatch", word: "No target" }, { swatch: "dots", word: "No current CSS test" }, { swatch: null, word: "Bar widths show distance" },
    ]);
    // A run's distances say the same, in the same words.
    const run = layout(segmentsOf([untimed("Warm-up", "2 km"), untimed("Cool-down", "1 km")]), { sport: "run" });
    expect(keyOf(run).at(-1).word).toBe("Bar widths show distance");
  });

  it("keys a target without its threshold by the threshold it is missing, never as no target", () => {
    // The sweet-spot ride without FTP: every step has a target, none an intensity.
    const rel = (relative) => ({ of: "ftp", relative, is_relative: true, value: null, unit: null, threshold: null });
    const ride = [{ ...step("Warm-up", 600, null, rel("60% FTP")), intent: "warmup" },
      // The seeded ride writes its recovery as an easy work step: it is not the main work.
      group("Main set", 3, [step("Work", 600, null, rel("98% FTP")), { ...step("Recovery", 300, null, rel("52% FTP")), intent: "recovery" }]),
      { ...step("Cool-down", 600, null, rel("50% FTP")), intent: "cooldown" }];
    const segs = layout(segmentsOf(ride));
    expect(segs.map((s) => s.tone)).toEqual(["relative", "main", "relative", "main", "relative", "main", "relative", "relative"]);
    expect(segs.every((s) => s.missing && s.word === "No current FTP test" && s.height === NO_TARGET_HEIGHT)).toBe(true); // nothing estimated
    expect(segs.every((s) => s.basis === "time")).toBe(true);
    expect(keyOf(segs)).toEqual([{ swatch: "dots", word: "No current FTP test" }]);
    // The run's Z2 steady run without threshold pace: its own words; the warm-up has no target.
    const pace = { of: "threshold_pace", relative: "Z2", is_relative: true, value: null, unit: null, threshold: null };
    const run = layout(segmentsOf([step("Warm-up", 480, null), step("Steady run", 1920, null, pace), step("Cool-down", 300, null)]));
    expect(keyOf(run)).toEqual([{ swatch: "hatch", word: "No target" }, { swatch: "dots", word: "No current threshold pace test" }]);
    expect(run.map((s) => s.missing)).toEqual([false, true, false]);
    // A resolved main effort is never marked missing: solid ink means a resolved main effort.
    expect(laid(SWEET_SPOT).some((s) => s.missing)).toBe(false);
  });

  it("knows a profile that would only repeat the session's one step: a single step without a target", () => {
    expect(repeatsTheStep([step("Easy run", 2400, null)])).toBe(true);
    // A target, a second step or a set each give the drawing something the step alone does not say.
    expect(repeatsTheStep([step("Steady", 2400, 0.8, watts("200", "80% FTP"))])).toBe(false);
    expect(repeatsTheStep([warm, step("Easy run", 2400, null)])).toBe(false);
    expect(repeatsTheStep([group("Strides", 6, [step("Stride", 20, null), step("Walk", 60, null, null, "rest")])])).toBe(false);
    expect(repeatsTheStep([])).toBe(false);
  });

  it("keeps the fixed share for a step with no duration that is not a distance, outlined and named", () => {
    const segs = layout(segmentsOf([step("Warm-up", 600, null), untimed("Climb", "to the top", "open_step"), untimed("Swim", "400 m")]),
      { sport: "swim" });
    expect(segs.map((s) => s.basis)).toEqual(["time", "time", "time"]);
    expect(keyOf(segs).map((k) => k.word)).toEqual(["No target", "No duration", "No current CSS test"]);
  });

  it("draws a step without a duration as tall as its intensity, and as low as no target without one", () => {
    const segs = layout(segmentsOf([step("Steady", 1800, 0.8), untimed("Climb", "open", "open_step", 0.91),
      untimed("Swim", "400 m")]));
    near(segs[1].height, heightOf(0.91)); // the intensity it resolved is kept
    expect(segs[2].height).toBe(NO_TARGET_HEIGHT); // none is invented
    expect(laid(SWIM_WITHOUT_CSS).every((s) => s.height === NO_TARGET_HEIGHT)).toBe(true);
    expect(laid(OPEN_RUN)[1].height).toBe(NO_TARGET_HEIGHT);
  });

  it("keeps heights between the floor and the top, and orders them by intensity", () => {
    expect(heightOf(0.3)).toBeGreaterThan(0);
    expect(heightOf(2)).toBe(1);
    expect(heightOf(0.98)).toBeGreaterThan(heightOf(0.83));
  });
});
