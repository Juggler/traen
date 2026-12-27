import { describe, expect, it } from "vitest";

import { amountOf, deltaRows, distanceLine, doneDistance, estimatedDistance, extraTargets, keyFigures, mainSet, outcomeSummary, planDistance, restWords, scoreCaption, scoreParts, sessionActions, setSummary, splitAmount, strengthCounts, targetParts, untimedDistance } from "./sessionView.js";
import { statusTag } from "./status.js";
import { asLine, capitalised, noteParagraphs, targetWords } from "./words.js";

// Steps shaped as the snapshot sends them (StepView): the gallery athlete's numbers, FTP 250 W,
// threshold pace 4:30 /km and CSS 1:50 /100 m.
const watts = (value, relative) => ({ of: "ftp", relative, is_relative: false, value, unit: "W", threshold: "FTP 250 W" });
const step = (name, measure, seconds, { intent = "work", kind = "work", target = null, intensity = null, ...rest } = {}) => ({
  kind, name, intent, measure, rpe: null, targets: target ? [target.relative] : [], equipment: [], children: [],
  intensity_target: target, profile: { duration_s: seconds, intensity, unresolved: null }, ...rest,
});
const group = (name, count, children) => ({ kind: "group", name, intent: "work", count, label: null, set_total: null,
  targets: [], equipment: [], children });

const RIDE = [
  step("Warm-up", "10 min", 600, { intent: "warmup", target: watts("150", "60% FTP"), intensity: 0.6 }),
  group("Main set", null, [
    step("Work 1", "10 min", 600, { target: watts("245", "98% FTP"), intensity: 0.98 }),
    step("Recovery", "5 min", 300, { intent: "recovery", target: watts("130", "52% FTP"), intensity: 0.52 }),
    step("Work 2", "10 min", 600, { target: watts("245", "98% FTP"), intensity: 0.98 }),
    step("Recovery", "5 min", 300, { intent: "recovery", target: watts("130", "52% FTP"), intensity: 0.52 }),
    step("Work 3", "10 min", 600, { target: watts("245", "98% FTP"), intensity: 0.98 }),
  ]),
  step("Cool-down", "10 min", 600, { intent: "cooldown", target: watts("125", "50% FTP"), intensity: 0.5 }),
];

const css = { of: "css", relative: "CSS +5 s/100 m", is_relative: false, value: "1:55", unit: "/100 m", threshold: "CSS 1:50 /100 m" };
const SWIM = [
  step("Warm-up", "300 m", 360, { intent: "warmup" }),
  { ...group("Drills", 6, [step("Catch-up drill", "50 m", 60, { intent: "technique" })]), set_total: "300 m" },
  { ...group("Main set", 8, [
    step("Main rep", "100 m", 115, { target: css, intensity: 0.96 }),
    step("Rest", "20 s", 20, { kind: "rest", intent: "recovery" }),
  ]), set_total: "800 m" },
  step("Cool-down", "400 m", 480, { intent: "cooldown" }),
];

const pace = { of: "threshold_pace", relative: "Z2", is_relative: false, value: "5:07–5:46", unit: "/km",
               threshold: "Threshold pace 4:30 /km" };
const RUN = [
  step("Warm-up", "8 min", 480, { intent: "warmup" }),
  step("Steady run", "32 min", 1920, { target: pace, intensity: 0.83 }),
  step("Cool-down", "5 min", 300, { intent: "cooldown" }),
];

describe("the structure table's words (UX-008, FEAT-004)", () => {
  it("reads the sweet-spot block as its set, with the recovery between", () => {
    const set = setSummary(RIDE[1]);
    expect(set.amount).toBe("3 × 10 min");
    expect(set.effort.intensity_target.value).toBe("245");
    expect(restWords(set.rest)).toBe("5 min recovery");
    expect(set.effortName).toBeNull(); // "Work 1", "Work 2", "Work 3" are not one name
  });

  it("reads the swim's main set as 8 × 100 m with its pace and its rest", () => {
    const set = setSummary(SWIM[2]);
    expect(set.amount).toBe("8 × 100 m");
    expect(targetParts(set.effort.intensity_target)).toEqual({ value: "1:55", unit: "/100 m", note: "CSS +5 s/100 m",
                                                                relative: false });
    expect(restWords(set.rest)).toBe("20 s rest");
    expect(set.effortName).toBeNull(); // "Main rep" says nothing "Main set" does not
  });

  it("names a repeat's effort when it says more than the set does", () => {
    expect(setSummary(SWIM[1])).toMatchObject({ amount: "6 × 50 m", effortName: "Catch-up drill", rest: null });
  });

  it("lists every step of an irregular set rather than summing it", () => {
    const pyramid = group("Pyramid", null, [step("Rep", "200 m", 200), step("Rest", "20 s", 20, { kind: "rest" }),
                                           step("Rep", "400 m", 400)]);
    expect(setSummary(pyramid)).toBeNull();
    const twoEfforts = group("Pairs", 4, [step("Fast", "50 m", 45), step("Easy", "50 m", 60)]);
    expect(setSummary(twoEfforts)).toBeNull();
    const nested = group("Outer", 2, [group("Inner", 2, [step("Rep", "100 m", 100)])]);
    expect(setSummary(nested)).toBeNull();
  });

  it("writes an absolute target with its relative one, and a relative one as relative", () => {
    expect(targetParts(watts("245", "98% FTP"))).toEqual({ value: "245", unit: "W", note: "98% FTP", relative: false });
    expect(targetParts({ of: "ftp", relative: "98% FTP", is_relative: true })).toEqual(
      { value: "98% FTP", unit: null, note: "Relative: no current FTP test", relative: true });
    expect(targetParts({ of: "css", relative: "CSS +5 s/100 m", is_relative: true }).note).toBe("Relative: no current CSS test");
    expect(targetParts(null)).toBeNull();
    expect(targetWords(watts("245", "98% FTP"))).toBe("245 W (98% FTP)");
  });

  it("skips the intensity chip a step with an intensity target repeats", () => {
    const s = { ...RIDE[0], targets: ["60% ftp", "85–95 rpm"] };
    expect(extraTargets(s)).toEqual(["85–95 rpm"]);
    expect(extraTargets({ ...s, intensity_target: null })).toEqual(["60% ftp", "85–95 rpm"]);
  });

  it("sets an amount's unit apart from its number, for a key figure", () => {
    expect(splitAmount("3 × 10 min")).toEqual({ value: "3 × 10", unit: "min" });
    expect(splitAmount("8 × 100 m")).toEqual({ value: "8 × 100", unit: "m" });
    expect(splitAmount("1.8 km")).toEqual({ value: "1.8", unit: "km" });
    expect(splitAmount("20 s")).toEqual({ value: "20", unit: "s" });
    expect(splitAmount("open")).toEqual({ value: "open", unit: null });
    expect(splitAmount(null)).toBeNull();
  });

  it("takes a step's amount from the plan, or its timed duration", () => {
    expect(amountOf(step("Steady", "32 min", 1920))).toBe("32 min");
    expect(amountOf({ ...step("Steady", null, 1920) })).toBe("32 min");
    expect(amountOf({ kind: "work", profile: null })).toBeNull();
  });

  it("finds the main set the hero's key figures name", () => {
    expect(mainSet(RIDE)).toMatchObject({ top: 1, name: "Main set", amount: "3 × 10 min", target: { value: "245" } });
    expect(restWords(mainSet(RIDE).rest)).toBe("5 min recovery");
    expect(mainSet(SWIM)).toMatchObject({ top: 2, name: "Main set", amount: "8 × 100 m", target: { value: "1:55" } });
    expect(mainSet(RUN)).toMatchObject({ top: 1, name: "Steady run", amount: "32 min", target: { value: "5:07–5:46" },
                                         rest: null });
    expect(mainSet([step("Easy", "20 min", 1200)])).toBeNull(); // no target anywhere
  });

  it("finds the relative main set of an athlete without the threshold", () => {
    const bare = (c) => ({ ...c, intensity_target: { of: "ftp", relative: c.intensity_target.relative, is_relative: true },
                           profile: { ...c.profile, intensity: null } });
    const relative = RIDE.map((s) => (s.kind === "group" ? { ...s, children: s.children.map(bare) } : bare(s)));
    expect(mainSet(relative)).toMatchObject({ name: "Main set", amount: "3 × 10 min", target: { relative: "98% FTP" } });
  });
});

describe("a strength session's size", () => {
  it("counts its exercises and their planned sets, never a note", () => {
    const mobility = { title: "Mobility", date: "2026-10-07", duration_min: 15, structure: { kind: "strength", blocks: [
      { items: [{ kind: "exercise", sets: [{}, {}] }, { kind: "note" }, { kind: "exercise", sets: [{}, {}] }] }] } };
    expect(strengthCounts(mobility)).toEqual({ exercises: 2, sets: 4, optional: 0 });
    // Optional sets stand beside the ones asked for; where every one is optional they are the session.
    mobility.structure.blocks[0].items[2].priority = "nice_to_have";
    expect(strengthCounts(mobility)).toEqual({ exercises: 2, sets: 2, optional: 2 });
    mobility.structure.blocks[0].items[0].priority = "nice_to_have";
    expect(strengthCounts(mobility)).toEqual({ exercises: 2, sets: 4, optional: 0 });
  });
});

describe("the session's one primary action (UX-004, UX-008)", () => {
  const run = { status: "today", structure: { kind: "endurance", steps: RUN }, activity_key: null, execution: null };

  it("completes a planned session", () => {
    expect(sessionActions(run)).toEqual({ primary: { kind: "toggle", label: "Mark completed" },
                                         toggle: { done: false, locked: false }, swim: false });
    expect(sessionActions({ ...run, status: "missed" }).primary.label).toBe("Mark completed");
  });

  it("keeps a hand mark's toggle as the primary, and has nothing left to press on a device's recording", () => {
    // Marked by hand: the pressed toggle stays where the thumb pressed it, never a new primary one landing
    // under the thumb (UI review 2026-12-02).
    const done = { ...run, status: "completed", activity_key: "7300000001", execution: { provenance: "manual_logged" } };
    expect(sessionActions(done)).toEqual({ primary: { kind: "toggle", label: "Completed" },
                                          toggle: { done: true, locked: false }, swim: false });
    // Recorded by a device: the recording is on the screen, the toggle locked.
    const watch = { ...done, execution: { provenance: "garmin_matched" } };
    expect(sessionActions(watch)).toEqual({ primary: null,
                                           toggle: { done: true, locked: true }, swim: false });
  });

  it("keeps the pressed toggle while a fresh mark's activity is still on its way", () => {
    expect(sessionActions({ ...run, status: "completed" }).primary).toEqual({ kind: "toggle", label: "Completed" });
  });

  it("starts a strength session of the day, resumes it while a required set is left, then is calm", () => {
    const strength = { status: "today", date: "2026-10-07", today: "2026-10-07", structure: { kind: "strength", blocks: [] },
                       activity_key: null, execution: null };
    const at = (session, running, started, left) => sessionActions(session, { running, started, left }).primary;
    expect(sessionActions(strength, { running: false, started: false, left: 8 })).toEqual({
      primary: { kind: "start", label: "Start session" }, toggle: null, swim: false });
    expect(at(strength, true, false, 8)).toEqual({ kind: "resume", label: "Resume" });
    const logging = { ...strength, status: "completed", activity_key: "m1", execution: { provenance: "manual_logged" } };
    expect(at(logging, false, true, 5)).toEqual({ kind: "resume", label: "Resume" });
    // Every required set logged and no clock: the done state, whatever stays optional.
    expect(at(logging, false, true, 0)).toEqual({ kind: "toggle", label: "Completed" });
    expect(at(logging, true, true, 0)).toEqual({ kind: "resume", label: "Resume" }); // the clock is still to stop
    expect(at({ ...logging, execution: { provenance: "garmin_matched" } }, false, true, 5)).toBe(null); // a device owns the log
    // A day gone by is logged afterwards, in its list; a day ahead not at all.
    expect(at({ ...strength, status: "missed", today: "2026-10-09" }, false, false, 8)).toEqual({ kind: "log" });
    expect(at({ ...strength, status: "planned", today: "2026-10-01" }, false, false, 8)).toBeNull();
  });

  it("sends a planned swim's report, as the old screen did, and keeps marking it done by hand", () => {
    const swim = { sport: "swim", status: "today", structure: { kind: "endurance", steps: SWIM }, activity_key: null,
                   execution: null };
    expect(sessionActions(swim)).toEqual({ primary: { kind: "swim", label: "Send" },
                                          toggle: { done: false, locked: false }, swim: true });
    // Marked by hand: the pressed toggle, as on every sport, the composer still there to upgrade the mark;
    // recorded by a watch, the composer is gone with the toggle.
    const done = { ...swim, status: "completed", activity_key: "s9", execution: { provenance: "manual_logged" } };
    expect(sessionActions(done)).toMatchObject({ primary: { kind: "toggle" }, swim: true });
    expect(sessionActions({ ...done, execution: { provenance: "garmin_matched" } }))
      .toMatchObject({ primary: null, swim: false });
  });
});

describe("a session dated after today is not completed ahead of its day (BH-49)", () => {
  // The server's status ladder says "planned" only for a session after the athlete's today
  // (plan_view._status), and the completion route refuses it: the screen does not offer it.
  const future = { status: "planned", structure: { kind: "endurance", steps: RIDE }, activity_key: null, execution: null };

  it("offers no completion toggle, and so no primary action, on a run or ride", () => {
    expect(sessionActions(future)).toEqual({ primary: null, toggle: null, swim: false });
    expect(sessionActions({ ...future, status: "today" }).toggle).toEqual({ done: false, locked: false });
    expect(sessionActions({ ...future, status: "missed" }).toggle).toEqual({ done: false, locked: false });
  });

  it("offers no set logging on a strength session", () => {
    const strength = { ...future, structure: { kind: "strength", blocks: [] } };
    expect(sessionActions(strength, { planned: 8, logged: 0, pending: 8 })).toEqual({
      primary: null, toggle: null, swim: false });
  });

  it("offers no swim report on a swim, whose parse the server refuses ahead of its day", () => {
    const swim = { ...future, sport: "swim", structure: { kind: "endurance", steps: SWIM } };
    expect(sessionActions(swim)).toEqual({ primary: null, toggle: null, swim: false });
    expect(sessionActions({ ...swim, status: "today" })).toMatchObject({ primary: { kind: "swim" }, swim: true });
  });

  it("keeps a mark already made, so it can still be taken back", () => {
    const marked = { ...future, status: "completed", activity_key: "man_1", execution: { provenance: "manual_logged" } };
    expect(sessionActions(marked).toggle).toEqual({ done: true, locked: false });
  });
});

describe("the session card's figures, true in every state (UX-003, UX-008)", () => {
  const ride = { sport: "bike", status: "planned", duration_min: 60, distance_label: null,
                 structure: { kind: "endurance", steps: RIDE }, execution: null };

  it("shows the plan's duration, and its distance when it has one", () => {
    expect(keyFigures(ride)).toEqual([
      { value: "1:00", unit: "h", caption: ["Duration"], size: "hero", metric: "duration", done: false }]);
    expect(keyFigures({ ...ride, distance_label: "1,800 m" })[1]).toEqual(
      { value: "1,800", unit: "m", caption: ["Distance"], size: "normal", metric: "distance", done: false });
  });

  it("shows a run's or ride's estimated distance where the plan states none, and says it is estimated", () => {
    const est = { ...ride, estimated_distance_label: "32.4 km" };
    expect(keyFigures(est)[1]).toEqual(
      { value: "32.4", unit: "km", caption: ["Distance", "estimated"], size: "normal", metric: "distance", done: false });
    expect(distanceLine(est)).toBe("≈ 32.4 km");
    // The plan's own distance wins; the estimate is not shown beside it.
    expect(keyFigures({ ...est, distance_label: "30 km" }).map((f) => f.caption)).toEqual([["Duration"], ["Distance"]]);
    expect(distanceLine({ ...est, distance_label: "30 km" })).toBe("30 km");
    expect(estimatedDistance(ride)).toBeNull();
  });

  it("states the result once: the done duration alone, with the plan as its caption", () => {
    const done = { ...ride, status: "completed", execution: { executed: true, score: 92.4, deltas: [
      { metric: "duration", label: "Duration", planned_label: "60 min", actual_label: "62 min", planned: 60, actual: 62 },
      { metric: "distance", label: "Distance", planned_label: null, actual_label: "30.2 km", actual: 30.2 },
      { metric: "load", label: "Load", planned_label: null, actual_label: "68", actual: 68 },
    ] } };
    // The distance and the score are "How it went"'s, which leaves out the duration the card states.
    expect(keyFigures(done)).toEqual([
      { value: "1:02", unit: "h", caption: ["Duration", "planned 1:00 h"], size: "hero", metric: "duration", done: true },
    ]);
    expect(deltaRows(done.execution, { omit: ["duration"] }).map((r) => r.metric)).toEqual(["distance", "load"]);
    // With no duration recorded, the done distance stands in for it.
    const noTime = { ...done, execution: { ...done.execution, deltas: done.execution.deltas.slice(1) } };
    expect(keyFigures(noTime)).toEqual([
      { value: "30.2", unit: "km", caption: ["Distance"], size: "hero", metric: "distance", done: true }]);
    // Marked a moment ago, before the result arrives: still the plan.
    expect(keyFigures({ ...ride, status: "completed" })[0].caption).toEqual(["Duration"]);
  });

  it("says when the score measured the duration only, and writes a swim's done distance in metres", () => {
    const swim = { sport: "swim", status: "completed", duration_min: 46, distance_label: "1,800 m",
      structure: { kind: "endurance", steps: SWIM }, execution: { executed: true, score: 100,
        components: [{ name: "duration", value: 100 }], deltas: [
          { metric: "duration", label: "Duration", planned_label: "46 min", actual_label: "45 min", planned: 46, actual: 45 },
          { metric: "distance", label: "Distance", planned_label: "1,800 m", actual_label: "1.8 km", planned: 1.8, actual: 1.8 },
        ] } };
    expect(keyFigures(swim)).toEqual([
      { value: "45", unit: "min", caption: ["Duration", "planned 46 min"], size: "hero", metric: "duration", done: true },
    ]);
    expect(deltaRows(swim.execution, { omit: ["duration"], plannedDistance: planDistance(swim) })).toEqual([
      { metric: "distance", label: "Distance", planned: "1,800 m", done: "1,800 m", delta: null }]);
    expect(scoreCaption(swim.execution.components)).toEqual(["Execution score", "duration only"]);
    expect(scoreCaption([{ name: "duration", value: 90 }, { name: "intensity", value: 80 }])).toEqual(["Execution score"]);
    expect(scoreCaption(null)).toEqual(["Execution score"]);
    // Whichever its one part, the caption names it, and no list of parts repeats it.
    expect(scoreCaption([{ name: "intensity", value: 80 }])).toEqual(["Execution score", "intensity only"]);
    expect(scoreCaption([{ name: "heart_rate", value: 80 }])).toEqual(["Execution score", "heart rate only"]);
    // A plan in kilometres, or a done distance already in metres, stays as it is.
    const went = (km, label = `${km} km`) => ({ metric: "distance", actual_label: label, actual: km });
    expect(doneDistance(went(30.2), "30 km")).toBe("30.2 km");
    expect(doneDistance(went(2.05), "2,000 m")).toBe("2,050 m");
    expect(doneDistance({ metric: "distance", actual_label: null, actual: null }, "2,000 m")).toBe(null);
    // The number, never its rounded label: a 2,350 m swim reads 2,350 m, as its recording's card.
    expect(doneDistance(went(2.35, "2.4 km"), "2,400 m")).toBe("2,350 m");
  });

  it("shows a swim without CSS by its distance, never by the 3 min of its timed rests", () => {
    const untimed = (s) => (s.kind === "group" ? { ...s, children: s.children.map(untimed) }
      : s.kind === "rest" ? s : { ...s, profile: { duration_s: null, intensity: null, unresolved: "distance_without_speed_anchor" } });
    const swim = { sport: "swim", status: "planned", duration_min: 3, distance_label: null,
                   structure: { kind: "endurance", steps: SWIM.map(untimed) }, execution: null };
    expect(untimedDistance(swim.structure.steps)).toBe(true);
    expect(untimedDistance(SWIM)).toBe(false);
    expect(keyFigures(swim)).toEqual([{ value: "1,800", unit: "m", caption: ["Distance", "no current CSS test"],
                                        size: "hero", metric: "distance", done: false }]);
    // The coach's own time for it is no sum of the rests: it leads (the phone review of 2026-12-27, where the
    // caption promised a time "once your CSS is known" beside a CSS the athlete had typed in).
    expect(keyFigures({ ...swim, duration_min: 40 }).map((f) => [f.value, f.unit, f.caption]))
      .toEqual([["40", "min", ["Duration"]], ["1,800", "m", ["Distance"]]]);
  });
});

describe("the plan's distance", () => {
  it("is the session's own when stated, else the sum of its steps' distances, and none with a timed step", () => {
    const totals = (steps) => ({ structure: { kind: "endurance", steps } });
    expect(planDistance({ distance_label: "2,000 m" })).toBe("2,000 m");
    const swim = [{ kind: "work", measure: "300 m" }, { kind: "group", set_total: "300 m" },
      { kind: "group", set_total: "800 m" }, { kind: "work", measure: "400 m" }];
    expect(planDistance(totals(swim))).toBe("1,800 m");
    expect(planDistance(totals([{ kind: "work", measure: "2 km" }, { kind: "rest", measure: "2 min" },
      { kind: "work", measure: "500 m" }]))).toBe("2.5 km");
    expect(planDistance(totals([{ kind: "work", measure: "10 min" }, { kind: "work", measure: "400 m" }]))).toBe(null);
    expect(planDistance(totals([]))).toBe(null);
  });
});

describe("how it went, in rows (ExecutionSummary)", () => {
  it("writes durations in the app's one format and fills a missing planned distance from the plan", () => {
    const swim = { distance_label: "1,800 m", execution: { deltas: [
      { metric: "duration", label: "Duration", planned_label: "46.2 min", actual_label: "48 min", delta_label: "+2 min",
        planned: 46.2, actual: 48 },
      { metric: "distance", label: "Distance", planned_label: null, actual_label: "1.8 km", actual: 1.75 },
      { metric: "load", label: "Load", planned_label: null, actual_label: "41", actual: 41 },
    ] } };
    expect(deltaRows(swim.execution, { plannedDistance: planDistance(swim) })).toEqual([
      { metric: "duration", label: "Duration", planned: "46 min", done: "48 min", delta: "+2 min" },
      // A swim planned in metres reads its done distance in metres too, from the number, not its rounded label.
      { metric: "distance", label: "Distance", planned: "1,800 m", done: "1,750 m", delta: null },
      { metric: "load", label: "Load", planned: null, done: "41", delta: null },
    ]);
  });

  it("writes a swim's planned distance, its done distance and the difference in metres", () => {
    // The server writes a swim's distance row in metres once the plan states a distance (plan_view.py).
    const swim = { distance_label: "1,800 m", execution: { deltas: [
      { metric: "distance", label: "Distance", planned_label: "1,800 m", actual_label: "1,750 m", delta_label: "−50 m",
        planned: 1.8, actual: 1.75 },
    ] } };
    expect(deltaRows(swim.execution, { plannedDistance: planDistance(swim) })).toEqual([
      { metric: "distance", label: "Distance", planned: "1,800 m", done: "1,750 m", delta: "−50 m" },
    ]);
  });

  it("keeps the server's labels where a row carries no numbers", () => {
    // The numbers are optional on the wire (DeltaView).
    const ex = { deltas: [{ metric: "duration", label: "Duration", planned_label: "84", actual_label: "90", delta_label: "+6" }] };
    expect(deltaRows(ex)).toEqual([{ metric: "duration", label: "Duration", planned: "84", done: "90", delta: "+6" }]);
  });

  it("names each part of the score by what it measures", () => {
    expect(scoreParts([{ name: "duration", value: 99.6 }, { name: "structure", value: 80 }]))
      .toEqual([{ name: "Duration on plan", value: 100 }, { name: "Structure on plan", value: 80 }]);
  });
});

describe("words shaped in the text, never by CSS (UX-002)", () => {
  it("capitalises a label and shapes the coach's notes like the purpose", () => {
    expect(capitalised("not reached")).toBe("Not reached");
    expect(capitalised("")).toBe("");
    expect(noteParagraphs("keep it smooth\n\nbreathe every third stroke.")).toEqual(
      ["Keep it smooth.", "Breathe every third stroke."]);
    expect(noteParagraphs("")).toEqual([]);
  });
});

describe("status and outcomes in words (UX-014)", () => {
  it("tags each status with a word", () => {
    expect(statusTag("completed")).toEqual({ label: "Done", tone: "done" });
    expect(statusTag("missed")).toEqual({ label: "Missed", tone: "missed" });
    expect(statusTag("today")).toEqual({ label: "To do", tone: "neutral" });
    expect(statusTag("completed", { done: 3, planned: 8 })).toEqual({ label: "Under way, 3 of 8 sets", tone: "partial" });
    expect(statusTag("completed", { done: 0, planned: 1 }).label).toBe("Under way, 0 of 1 set");
  });

  it("says the outcomes of a set, most common first", () => {
    expect(outcomeSummary(["on_target", "on_target", "on_target"])).toBe("3 on target");
    expect(outcomeSummary(["under", "on_target", "on_target"])).toBe("2 on target, 1 under");
    expect(outcomeSummary(["not_reached"])).toBe("1 not reached");
    expect(outcomeSummary([])).toBe("");
  });

  it("writes a purpose as a sentence", () => {
    expect(asLine("build aerobic endurance")).toBe("Build aerobic endurance.");
    expect(asLine("Done already.")).toBe("Done already.");
    expect(asLine("  ")).toBe("");
  });
});
