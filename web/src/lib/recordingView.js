// A recording as the screens show it, on a done session (SessionDetail) and on an unplanned activity
// (ActivityDetail): the card's figures, the rows of its efforts or laps, and which of its channels the
// chart draws. Every number is the payload's (`ActivityDetailPayload`); this chooses, words and formats.
import { fmtDate } from "./dates.js";
import { durationParts, fmtDuration, hms, stepDuration } from "./durations.js";
import { outcomeSummary, planDistance } from "./sessionView.js";
import { bare, fmtNum, kmh, pace, paceUnit, tempC, whole } from "./units.js";
import { isExecuted } from "./status.js";
import { verdictWords } from "./weekView.js";
import { capitalised } from "./words.js";
import { comparesZones } from "./zones.js";

/** Under this many metres a course is flat: its climbing, its descent and its profile say nothing. */
export const FLAT_M = 10;

/** Whether a session's recording is its screen (SessionDetail): it is done and has one, on every sport but
 *  strength, whose log is. Such a screen takes a wider column on a desktop (desk.js). */
export const showsRecording = (session) =>
  !!session?.recording && isExecuted(session.status) && session.structure?.kind !== "strength";

/** The card's figures, at most six, in the order a session is told: how long, how far, how hard, what it
 *  cost. One that was not recorded leaves its place to the next. */
export function doneFigures(rec) {
  if (!rec) return [];
  const h = rec.headline ?? {};
  const swim = rec.sport === "swim";
  const bike = rec.sport === "bike";
  const time = durationParts(rec.duration_min) ?? {};
  const secs = h.moving_duration_s || h.duration_s;
  const speed = secs && h.distance_km ? (h.distance_km * 1000) / secs : null;
  // A swim's pace is the stored one alone: its distance over the logged minutes puts the wall rest in.
  const paced = h.avg_pace ?? (speed && !swim ? bare(pace(speed, rec.sport)) : null);
  const metres = h.distance_km ? h.distance_km * 1000 : null;
  const climb = h.elevation_gain_m >= FLAT_M ? { caption: "Climbing", value: whole(h.elevation_gain_m), unit: "m" } : null;
  return [
    { caption: "Duration", ...time },
    { caption: "Distance", value: metres && (swim ? whole(metres) : fmtNum(h.distance_km, bike ? 1 : 2)), unit: swim ? "m" : "km" },
    bike && h.avg_power != null ? { caption: "Avg power", value: h.avg_power, unit: "W" }
      : bike ? { caption: "Avg speed", value: speed && kmh(speed), unit: "km/h" }
        : { caption: "Avg pace", value: metres && paced, unit: paceUnit(rec.sport) },
    h.avg_hr == null && Math.round((h.strap_hr?.measured_s ?? 0) / 60) ? { caption: `Avg HR, ${whole(h.strap_hr.measured_s / 60)} min`, value: h.strap_hr.avg, unit: "bpm" }
      : { caption: "Avg HR", value: h.avg_hr, unit: "bpm" },
    { caption: rec.estimated_load ? "Load, estimated" : "Load", value: h.load_score != null ? whole(h.load_score) : null },
    climb,
  ].filter((f) => f?.value);
}

/** How much of a run its chest strap measured, "heart rate from 48 of 61 min"; null where it measured it all
 *  and where the recording does not say. The rest was discarded, so the trace has gaps and the figures leave it out. */
export function strapMinutes(rec) {
  const strap = rec?.headline?.strap_hr;
  if (!strap) return null;
  const [measured, all] = [strap.measured_s, strap.timer_s].map((s) => Math.round(s / 60));
  return measured === all ? null : measured ? `heart rate from ${measured} of ${all} min` : "no heart rate the strap measured well";
}

/** Where it was done and in what weather, and how much of its heart rate counts: the card's small print. */
export function doneWhere(rec) {
  const w = rec?.weather;
  return [rec?.headline?.location_name,
    w?.temp_c != null ? [tempC(w.temp_c), w.description?.toLowerCase()].filter(Boolean).join(", ") : null,
    strapMinutes(rec)].filter(Boolean).map((part, i) => (i ? part : capitalised(part)));
}

/** When it was done, on the card's date line: "Sat 3 Oct, 07:05". The recording's own day, never the
 *  plan's: a session can be done on another. */
export const doneWhen = (rec) => [fmtDate(rec.date), rec.start].filter(Boolean).join(", ");

/** What the plan asked of the whole session, for the line under the done figures: "Planned 1:37 h, 8 km,
 *  load 92", its day first when it was done on another ("Planned Sat 3 Oct, 1:37 h"); null when it set
 *  none of them. */
export function plannedLine(session) {
  const of = (metric) => (session?.execution?.deltas ?? []).find((d) => d.metric === metric && d.planned != null);
  const parts = [
    session?.recording && session.recording.date !== session.date ? fmtDate(session.date) : null,
    fmtDuration(of("duration")?.planned ?? session?.duration_min),
    of("distance")?.planned_label ?? planDistance(session),
    of("load") ? `load ${of("load").planned_label}` : null,
  ].filter(Boolean);
  return parts.length ? `Planned ${parts.join(", ")}` : null;
}

/** Where a steady session was planned and how long it was there: "In Z1 for 10 of the 65 min planned". A card can say
 *  Done and the planned minutes over a run that was hardly in its zone, and the zones' chart comes last (the phone
 *  review of 12-27). Null where no zone holds more than half of the planned minutes, or the recording has no minutes in
 *  the system the plan's zone is of (a power target on a ride without a power meter). */
function steadyLine(session) {
  const all = session?.execution?.zones ?? [];
  const main = all.reduce((a, b) => ((b.planned_min ?? 0) > (a?.planned_min ?? 0) ? b : a), null);
  if (!main || !comparesZones(all.filter((z) => z.sport === main.sport && z.metric === main.metric))) return null;
  if (2 * main.planned_min <= all.reduce((t, z) => t + (z.planned_min ?? 0), 0)) return null;
  const [asked, done] = [main.planned_min, main.actual_min ?? 0].map(Math.round);
  return `In ${main.zone} for ${done < asked ? `${done} of ` : ""}the ${asked} min planned`;
}

/** How closely the session followed its plan, and how its efforts landed: "As planned", "7 on target, 1
 *  under"; a session with no efforts, how long it was in its zone. Parts of one line; empty where nothing was
 *  compared. */
export function resultParts(session, parts = []) {
  const judged = parts.filter((p) => p.kind === "effort" && p.outcome && p.outcome !== "extra").map((p) => p.outcome);
  const sets = session?.execution?.sets ?? [];
  const outcomes = judged.length ? judged : sets.flatMap((s) => s.outcomes ?? []);
  return [verdictWords(session), outcomes.length ? outcomeSummary(outcomes) : steadyLine(session)].filter(Boolean);
}

/** What a part or a lap put out, as its table's column: watts on a ride that has them, speed on one that
 *  has not, a pace otherwise. `{ unit, of(row) }`; `of` takes `{ power, speed }`. */
function outputColumn(sport, rows) {
  if (sport === "bike" && rows.some((r) => r.power != null)) return { unit: "W", of: (r) => (r.power != null ? whole(r.power) : null) };
  if (sport === "bike") return { unit: "km/h", of: (r) => (r.speed ? kmh(r.speed) : null) };
  return { unit: paceUnit(sport), of: (r) => (r.speed ? bare(pace(r.speed, sport)) : null) };
}

const distanceText = (metres, sport) =>
  (metres == null ? null : sport === "swim" || metres < 1000 ? `${whole(metres)} m` : `${fmtNum(metres / 1000, 2)} km`);

/** A target in its channel's unit: "225 W", "138–188 W", "under 143 bpm", "4:10 /km". A zone's floor of
 *  nothing (Z1's) is no floor. */
export function targetText(target, sport) {
  if (!target?.channel) return null;
  const { channel, value, low, high } = target;
  const said = channel === "speed" ? (v) => pace(v, sport) : (v) => `${whole(v)} ${channel === "power" ? "W" : "bpm"}`;
  if (value != null) return said(value);
  // A faster speed is a lower pace, so a band of paces reads from its fast end, as the plan writes it.
  const [from, to] = channel === "speed" ? [high, low] : [low, high];
  if (low && high) return `${said(from).split(" ")[0]}–${said(to)}`;
  if (high) return channel === "speed" ? `slower than ${said(high)}` : `under ${said(high)}`;
  return low ? (channel === "speed" ? `faster than ${said(low)}` : `over ${said(low)}`) : null;
}

const amountText = (t, sport) =>
  (t?.distance_m ? distanceText(t.distance_m, sport) : t?.duration_s ? stepDuration(t.duration_s) : null);

/** What the plan asked of one effort: "20 min at 225 W", or the half of it the step gave. */
const askText = (t, sport) => [amountText(t, sport), targetText(t, sport)].filter(Boolean).join(" at ") || null;

/** One set's heading, what the plan asked of it: "2 × 20 min at 225 W". Null without a plan, or where its
 *  efforts were not alike (a ladder, over-unders): each row says its own then (`asked`). */
function setHead(efforts, sport) {
  const said = efforts.filter((p) => p.outcome !== "extra").map((p) => p.target);
  const ask = askText(said[0], sport);
  if (!amountText(said[0], sport) || said.some((t) => askText(t, sport) !== ask)) return null;
  return `${said.length > 1 ? `${said.length} × ` : ""}${ask}`;
}

const OUTCOME = { under: "Under", over: "Over", extra: "Extra", missed: "Not done", not_reached: "Not reached" };

/**
 * The recording's efforts as a table: `{ output, sets }`, each set its `head` (what the plan asked, once;
 * on its rows as `asked` where they differ) and its `rows`, what came before the first and after the last
 * among them. `labels` names each effort by its number in its set, for the chart to mark it by. Null for a
 * recording with no efforts.
 */
export function effortTable(parts, sport) {
  if (!parts?.some((p) => p.kind === "effort")) return null;
  const output = outputColumn(sport, parts.map((p) => ({ power: p.avg_power, speed: p.avg_speed_ms })));
  const row = (p, label) => ({
    id: p.id, label, quiet: p.kind !== "effort", time: p.duration_s != null ? hms(p.duration_s) : null,
    distance: distanceText(p.distance_m, sport), output: output.of({ power: p.avg_power, speed: p.avg_speed_ms }),
    hr: p.avg_hr, outcome: p.outcome, word: OUTCOME[p.outcome] ?? null, done: p.start_s != null,
  });
  const sets = [];
  const labels = {};
  for (const p of parts) {
    if (p.kind !== "effort") {
      sets.push({ key: p.id, head: null, rows: [row(p, p.kind === "before" ? "Before" : "After")] });
      continue;
    }
    const set = p.outcome === "extra" ? sets.at(-1)?.set ?? null : p.target?.set_id ?? null;
    let last = sets.at(-1);
    if (!last?.efforts || last.set !== set) sets.push(last = { key: p.id, set, efforts: [], rows: [] });
    last.efforts.push(p);
    labels[p.id] = String(last.efforts.length);
    last.rows.push(row(p, labels[p.id]));
  }
  for (const s of sets) {
    if (!s.efforts) continue;
    s.head = setHead(s.efforts, sport);
    if (!s.head) s.efforts.forEach((p, i) => { s.rows[i].asked = askText(p.target, sport); });
  }
  return { output: output.unit, sets, labels };
}

/** The laps as the same table, for a recording whose efforts are none: a run's kilometres. */
export function lapTable(laps, sport) {
  if (!laps?.length) return null;
  const of = (l) => ({ power: l.avg_power, speed: l.duration_s && l.distance_m ? l.distance_m / l.duration_s : null });
  const output = outputColumn(sport, laps.map(of));
  return {
    output: output.unit, labels: {},
    sets: [{ key: "laps", head: null, rows: laps.map((l, i) => ({
      id: `lap:${i}`, label: String(i + 1), quiet: false, done: true, time: hms(l.duration_s),
      distance: distanceText(l.distance_m, sport), output: output.of(of(l)), hr: l.avg_hr, outcome: null, word: null,
    })) }],
  };
}

/** The most laps the screen lists under the chart; more stay in their fold. */
export const LAPS_LISTED = 15;

/**
 * The done minutes in zone where the plan has none to compare them with, as the comparison's own rows
 * (ZoneCompareBar): the system the sport is steered by first (power on a ride that has it, else heart
 * rate), then the other.
 */
export function doneZones(rec) {
  const z = rec?.zones ?? {};
  const rows = (map, metric) => Object.entries(map ?? {}).map(([zone, min]) => ({ zone, metric, planned_min: null, actual_min: min }));
  const all = [rec?.sport === "bike" ? rows(z.power, "power") : [], rows(z.hr, "heart_rate")];
  return all.filter((r) => r.some((x) => Math.round(x.actual_min ?? 0) > 0));
}

