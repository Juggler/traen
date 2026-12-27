// The intensity profile's geometry (m003 FEAT-005, UX-006): a session's steps as a row of
// segments, each as wide as its duration and as tall as its intensity. The server computes
// both per step (StepView.profile: duration_s, intensity as a fraction of the threshold, or an
// unresolved reason); this module only lays them out, and never invents a number.

import { stepDuration } from "./durations.js";
import { metresOf } from "./units.js";
import { inSentence, targetWords } from "./words.js";

/** Intensity (a fraction of threshold) at the bottom and the top of the drawing. */
export const FLOOR = 0.4;
export const CEILING = 1.2;
/** A step without an intensity (no target, or a target whose threshold is missing) draws at this height. */
export const NO_TARGET_HEIGHT = 0.22;
/** A step with no resolvable duration takes this share of the width, outlined, and says so. */
export const UNRESOLVED_SHARE = 0.1;
/** Laid out by distance, a rest between efforts is a sliver of this share of the row, all of them together at most REST_SHARE. */
export const REST_SLIVER = 0.012;
export const REST_SHARE = 0.06;

/** The threshold a target is set against, as the athlete reads its name. */
export const THRESHOLD_NAME = { ftp: "FTP", lthr_bike: "LTHR", lthr_run: "LTHR", threshold_pace: "threshold pace", css: "CSS" };
/** The threshold that times a distance, by sport: a swim's CSS, a run's threshold pace. */
export const PACE_ANCHOR = { swim: "CSS", run: "threshold pace" };

/** What is missing where a threshold sets nothing: "No current CSS test". True of one never given, of one the athlete
 *  typed in (Profile holds it for reference: "No current CSS test" stood beside it, the phone review of 12-27) and of an old one. */
export const noTest = (name) => `No current ${name} test`;

/** What the key says for a target whose threshold sets nothing: "No current FTP test". */
export function missingWord(target) {
  const name = THRESHOLD_NAME[target?.of];
  return name ? noTest(name) : noTest("threshold");
}

/** Why a step has no duration, in the words the profile's key says once for all such steps. */
function unresolvedWord(reason, sport) {
  if (reason === "distance_without_speed_anchor") return noTest(PACE_ANCHOR[sport] ?? "threshold pace");
  return "No duration";
}

/** Whether a measure is a distance ("400 m", "1,500 m", "1.2 km") rather than a time: `metresOf` reads it. */
const isDistance = (measure) => metresOf(measure) != null;

/** A step between efforts rather than one: a rest, or a recovery the plan wrote as an easy work step. */
const between = (s) => s.kind === "rest" || s.intent === "recovery" || s.intent === "rest";

/** Height in [0, 1] of a segment of this intensity; a missing intensity is the no-target height. */
export function heightOf(intensity) {
  if (intensity == null) return NO_TARGET_HEIGHT;
  const h = (intensity - FLOOR) / (CEILING - FLOOR);
  return Math.max(0.12, Math.min(1, h));
}

/**
 * Flatten a session's steps into profile segments. A group repeats its children `count`
 * times; every segment remembers the top-level step it belongs to, so labels can be per step,
 * and the group it sits in (`group`: its name and its repeat count, null for a plain step), so
 * a caption can name the set rather than one rep of it. A group without a name of its own
 * takes the name of the group around it: a repeat inside the "Main set" block is the main set.
 */
export function segmentsOf(steps) {
  const out = [];
  (steps ?? []).forEach((step, top) => {
    const push = (st, group) => {
      if (st.kind === "group") {
        const inner = { name: st.name || group?.name || "", count: st.count ?? 1 };
        for (let i = 0; i < inner.count; i += 1) (st.children ?? []).forEach((c) => push(c, inner));
        return;
      }
      if (!st.profile) return;
      out.push({
        top,
        name: st.name,
        kind: st.kind,
        intent: st.intent ?? null,
        measure: st.measure ?? null,
        metres: metresOf(st.measure),
        seconds: st.profile.duration_s ?? null,
        intensity: st.profile.intensity ?? null,
        zone: st.profile.zone_rank ?? null,
        unresolved: st.profile.unresolved ?? null,
        targeted: !!st.intensity_target,
        target: st.intensity_target ?? null,
        group,
      });
    };
    push(step, null);
  });
  return out;
}

/**
 * The work a session is built around: the top-level step holding its hardest targeted effort,
 * the longer one on a tie. A warm-up can be as long as an interval, never as hard. With no
 * intensity anywhere (an athlete without the threshold yet, so every target is relative), it is
 * the longest targeted work step: the hero still shows that target, labelled relative (FEAT-004).
 */
function mainTop(segments) {
  let best = null;
  for (const s of segments) {
    if (s.kind !== "work" || !s.targeted || s.seconds == null || s.intensity == null) continue;
    if (!best || s.intensity > best.intensity || (s.intensity === best.intensity && s.seconds > best.seconds)) best = s;
  }
  if (best) return best.top;
  for (const s of segments) {
    if (s.kind !== "work" || !s.targeted || s.intent === "warmup" || s.intent === "cooldown") continue;
    if (!best || (s.seconds ?? 0) > (best.seconds ?? 0)) best = s;
  }
  return best ? best.top : null;
}

/**
 * The session's main effort and its target, for the figure beside the title: the hardest
 * targeted work segment, the longer one on a tie, with `label`, the words that name it. A
 * plain step is named as itself ("Steady run"). An effort inside a group is named by the set
 * it belongs to: the group's name and how many equal efforts its step holds ("Main set ·
 * 3 × 10 min"), so the figure never names one rep of three. None when no step has a target.
 */
export function mainSegment(steps) {
  const segments = segmentsOf(steps);
  const top = mainTop(segments);
  if (top == null) return null;
  const main = segments.filter((s) => s.top === top && s.kind === "work" && s.target)
    .reduce((a, b) => (!a || (b.intensity ?? 0) > (a.intensity ?? 0) ? b : a), null);
  if (!main.group) return { ...main, label: main.name };
  const reps = segments.filter((s) => s.top === top && s.kind === "work"
    && s.seconds === main.seconds && s.intensity === main.intensity).length;
  const name = main.group.name || (reps > 1 ? "" : main.name);
  const effort = reps > 1 ? `${reps} × ${repLength(main)}` : repLength(main);
  return { ...main, label: [name, effort].filter(Boolean).join(" · ") };
}

/**
 * Lay the segments out: x and width as fractions of the row, height in [0, 1], and a tone:
 * "main" (the session's main work), "work", "rest", "no-target" (no target: hatched), "relative"
 * (a target whose threshold the athlete does not have yet, with `word` naming it, "No current FTP test") or
 * "unresolved" (no duration: outlined, with the word the key says for it). `missing` marks every
 * step whose threshold is missing, the main work's included: all of them are drawn dotted, the
 * main work's dots in ink, so solid ink only ever means a resolved main effort. No height is ever
 * invented: a step without an intensity is as low as a step without a target.
 *
 * The row is laid out by time (`basis` "time"). When a step has no time but every effort is a
 * distance the plan wrote (a swim without CSS, a run without threshold pace), it is laid out by
 * those distances instead (`basis` "distance"), the rests between efforts as fixed slivers: timing
 * only the rests would draw a swim as mostly rest. Otherwise an untimed step takes a fixed share,
 * outlined. `sport` names the threshold a distance needs ("No current CSS test").
 */
export function layout(segments, { sport = null } = {}) {
  const untimed = segments.filter((s) => s.seconds == null);
  const byDistance = untimed.length > 0 && segments.some((s) => s.metres != null)
    && segments.every((s) => s.metres != null || between(s));
  const main = mainTop(segments);
  // The main work is the main step's efforts; its recoveries, even written as easy work, are not.
  const isMain = (s) => s.top === main && s.kind === "work" && !between(s);
  const toneOf = (s) => {
    if (s.seconds == null && !byDistance) return "unresolved";
    if (s.intensity == null) {
      if (!s.targeted) return "no-target";
      return isMain(s) ? "main" : "relative";
    }
    return isMain(s) ? "main" : s.kind === "work" ? "work" : "rest";
  };
  const wordOf = (s, tone) => {
    if (tone === "unresolved") return unresolvedWord(s.unresolved, sport);
    if (s.intensity == null && s.targeted) return missingWord(s.target);
    return null;
  };
  let widthOf;
  if (byDistance) {
    const slivers = segments.filter((s) => s.metres == null).length;
    const each = slivers ? Math.min(REST_SLIVER, REST_SHARE / slivers) : 0;
    const metres = segments.reduce((t, s) => t + (s.metres ?? 0), 0);
    const scale = (1 - each * slivers) / metres;
    widthOf = (s) => (s.metres == null ? each : s.metres * scale);
  } else {
    const known = segments.filter((s) => s.seconds != null).reduce((t, s) => t + s.seconds, 0);
    // With nothing timed, the unresolved steps share the whole row.
    const unresolvedTotal = known > 0 ? Math.min(0.4, untimed.length * UNRESOLVED_SHARE) : 1;
    const scale = known > 0 ? (1 - unresolvedTotal) / known : 0;
    const each = untimed.length ? unresolvedTotal / untimed.length : 0;
    widthOf = (s) => (s.seconds == null ? each : s.seconds * scale);
  }
  let x = 0;
  return segments.map((s) => {
    const width = widthOf(s);
    const tone = toneOf(s);
    const seg = { ...s, x, width, height: heightOf(s.intensity), tone, word: wordOf(s, tone),
                  missing: tone !== "unresolved" && s.intensity == null && s.targeted,
                  basis: byDistance ? "distance" : "time" };
    x += width;
    return seg;
  });
}

/**
 * The profile's key, once per meaning: the hatching of steps without a target ("No target"), the
 * dots of steps whose threshold is missing, by its name ("No current FTP test"), on every sport and whether
 * or not the main work is one of them, the outlined steps without a duration ("No duration"), and,
 * laid out by distance, a plain note that the bars' widths are distances ("Bar widths show
 * distance"). Why there is no time is the session card's to say, once, beside its distance
 * (sessionView.keyFigures): every reviewer of 2026-12-02 found "Widths by distance · no CSS yet"
 * cryptic.
 */
export function keyOf(laid) {
  const out = [];
  if (laid.some((s) => s.tone === "no-target")) out.push({ swatch: "hatch", word: "No target" });
  for (const word of new Set(laid.filter((s) => s.missing).map((s) => s.word))) out.push({ swatch: "dots", word });
  for (const word of new Set(laid.filter((s) => s.tone === "unresolved").map((s) => s.word))) {
    if (!out.some((k) => k.word === word)) out.push({ swatch: "outline", word });
  }
  if (laid[0]?.basis === "distance") out.push({ swatch: null, word: "Bar widths show distance" });
  return out;
}

/**
 * Whether the profile would only repeat the session's one step: a session of a single step (not a
 * set) without a target draws one flat hatched bar, which says nothing the card and the table do
 * not, so the session card draws no profile for it (UI review 2026-12-02, all three reviewers).
 */
export function repeatsTheStep(steps) {
  const list = steps ?? [];
  return list.length === 1 && list[0]?.kind !== "group" && !list[0]?.intensity_target;
}

/** One rep as the plan wrote it: a distance rep by its distance ("800 m"), anything else by its time. */
function repLength(segment) {
  if (isDistance(segment.measure)) return segment.measure;
  return segment.seconds == null ? segment.measure : stepDuration(segment.seconds);
}

/**
 * A group's set, when its efforts are equal, whether the plan wrote a repeat count or the
 * efforts one by one: how many, how much, and the recovery between them when every recovery
 * is the same length. An effort is said in the plan's own unit: a distance rep by its distance
 * ("8 × 100 m", timed or not, as the structure table says it), anything else by its time. None
 * when the efforts differ.
 */
function setOf(segments) {
  // A recovery the plan wrote as an easy work step (a ride's "Recovery" spin, intent "recovery") is
  // the set's rest, as a rest step is (`between`): the efforts are the rest of its work.
  const work = segments.filter((s) => s.kind === "work" && !between(s));
  if (work.length < 2) return null;
  const length = (s) => (isDistance(s.measure) ? s.measure : s.seconds);
  if (length(work[0]) == null || !work.every((s) => length(s) === length(work[0]))) return null;
  const rest = segments.filter(between);
  const even = rest.length > 0 && rest.every((s) => s.seconds != null && s.seconds === rest[0].seconds);
  return { reps: work.length, work: isDistance(work[0].measure) ? work[0].measure : stepDuration(work[0].seconds),
           recovery: even ? stepDuration(rest[0].seconds) : null };
}

/** A step's distance as the plan wrote it: a group's is its total. */
function distanceOf(step) {
  const measure = step.kind === "group" ? step.set_total : step.measure;
  return isDistance(measure) ? measure : null;
}

/**
 * One label per top-level step, anchored where the step starts: how much of it there is, in the
 * plan's own unit, and its name. A step the plan wrote as a distance reads as that distance,
 * timed or not ("300 m", as the structure table says it); a timed one reads as its duration; a
 * set as its repeat and its recovery ("3 × 10 min / 5 min", "8 × 100 m / 20 s"), and an open
 * step as "Open"; the profile's key says once why a step has no time. The main step's label
 * also carries the target of its hardest effort, for `describe`.
 */
export function labels(steps, laid) {
  const out = [];
  (steps ?? []).forEach((step, top) => {
    const mine = laid.filter((s) => s.top === top);
    if (!mine.length) return;
    const x = mine[0].x;
    const width = mine.reduce((t, s) => t + s.width, 0);
    const name = step.name || step.label || "";
    const main = mine.filter((s) => s.tone === "main")
      .reduce((a, b) => (!a || b.intensity > a.intensity ? b : a), null);
    const target = main?.target ?? null;
    const set = step.kind === "group" ? setOf(mine) : null;
    const value = set ? `${set.reps} × ${set.work}${set.recovery ? ` / ${set.recovery}` : ""}`
      : distanceOf(step) ?? (mine.every((s) => s.seconds != null) ? stepDuration(mine.reduce((t, s) => t + s.seconds, 0))
        : "Open");
    out.push({ top, x, width, name, value, set, target });
  });
  return out;
}

/**
 * The profile in words, for a screen reader: each step's duration and name, the main effort's
 * target, and a set's recoveries. "10 min warm-up, 3 × 10 min main set at 245 W (98% FTP) with
 * 5 min recoveries, 10 min cool-down".
 */
export function describe(lbls) {
  return lbls.map((l) => {
    const at = targetWords(l.target);
    return [
      `${l.set ? `${l.set.reps} × ${l.set.work}` : l.value} ${inSentence(l.name)}`.trim(),
      at && `at ${at}`,
      l.set?.recovery && `with ${l.set.recovery} recoveries`,
    ].filter(Boolean).join(" ");
  }).join(", ");
}

/**
 * Where the profile's labels go, in pixels: each at its step's start (`xs`), pushed right so it
 * clears the one before by `gap`, the last flush right when `flushLast`, and pulled back left from
 * the end. Null when they cannot all fit in `width`.
 */
export function placeRow(xs, widths, width, gap, flushLast = true) {
  const n = xs.length;
  if (!n) return [];
  const out = xs.slice();
  for (let i = 1; i < n; i += 1) out[i] = Math.max(out[i], out[i - 1] + widths[i - 1] + gap);
  out[n - 1] = flushLast ? width - widths[n - 1] : Math.min(out[n - 1], width - widths[n - 1]);
  for (let i = n - 2; i >= 0; i -= 1) out[i] = Math.min(out[i], out[i + 1] - gap - widths[i]);
  return out[0] < -0.5 ? null : out.map((x) => Math.max(0, x));
}

/**
 * The labels laid out in one row, or, when `rows` allows two and one is crowded, staggered over
 * two: the first, third, … above, the second, fourth, … below, each still at its step's start, so
 * every label keeps its name. Returns `{ x, row }` per label, or null when even that is crowded.
 * The last label stays flush right in whichever row holds it, unless `flushLast` is false (the
 * session's last step is not among them).
 */
export function placeLabels(fractions, widths, width, { gap = 8, rows = 1, flushLast = true } = {}) {
  const xs = fractions.map((f) => f * width);
  const one = placeRow(xs, widths, width, gap, flushLast);
  if (one) return one.map((x) => ({ x, row: 0 }));
  if (rows < 2 || xs.length < 2) return null;
  const last = xs.length - 1;
  const placed = new Array(xs.length);
  for (const row of [0, 1]) {
    const idx = xs.map((_, i) => i).filter((i) => i % 2 === row);
    const got = placeRow(idx.map((i) => xs[i]), idx.map((i) => widths[i]), width, gap, flushLast && idx.includes(last));
    if (!got) return null;
    idx.forEach((i, k) => { placed[i] = { x: got[k], row }; });
  }
  return placed;
}
