// What a chart draws of a plot at a range (traen/schemas/dashboard.py). The wire carries long series
// as columns from a start, built once at the card's longest range; this reads them back into the
// points, weeks and days the chart kit draws, and keeps the part from where the chosen range starts.
// Nothing here computes a number or a sentence: those are the server's, per range (D27). Each week
// also carries the page a tap on its bar opens (`href`): its week on the Calendar, or the one session
// the bar stands for where the plot names one (Long sessions), and none for a week with none. A body
// trend keeps the recorded illnesses that reach into the range drawn, as bands (D221); the Illness
// card's rows open their first day's week the same way.
import { addDays, isoWeekLabel, mondayOf } from "../dates.js";
import { routeHash } from "../routes.js";
import { curveFrom, zonesFrom } from "./estimates.js";

const weekHref = (start) => routeHash({ kind: "calendar", week: start });
const sessionHref = (s) => (!s ? null
  : s.session_id ? routeHash({ kind: "session", id: s.session_id }) : routeHash({ kind: "activity", key: s.activity_key }));

/** A week-bars plot's weeks: past before `current`, the current one, drafted after it. */
export function weeksOf(plot) {
  const state = (i) => (i < plot.current ? "past" : i === plot.current ? "current" : "drafted");
  return (plot.done ?? []).map((done, i) => {
    const start = addDays(plot.start, 7 * i);
    return {
      iso_week: isoWeekLabel(mondayOf(start)), start, state: state(i), done, planned: plot.planned?.[i] ?? null,
      href: plot.sessions ? sessionHref(plot.sessions[i]) : weekHref(start),
    };
  });
}

/** An intensity plot's weeks, the last the current one. */
export function intensityWeeksOf(plot) {
  const last = (plot.low ?? []).length - 1;
  return (plot.low ?? []).map((low, i) => {
    const start = addDays(plot.start, 7 * i);
    return {
      iso_week: isoWeekLabel(mondayOf(start)), start, state: i === last ? "current" : "past",
      low, moderate: plot.moderate[i], high: plot.high[i], unread: plot.unread[i], href: weekHref(start),
    };
  });
}

/** A day series of CTL, ATL and TSB as days, each with its TSB band where the series carries one (the history). */
export function loadDaysOf(series) {
  if (!series?.start) return [];
  return series.ctl.map((ctl, i) => ({
    date: addDays(series.start, i), ctl, atl: series.atl[i], tsb: series.tsb[i], band: series.band?.[i] ?? null,
  }));
}

/** A trend's readings as points, and its average and baseline beside them. */
export function trendPointsOf(plot) {
  const step = plot.step === "week" ? 7 : 1;
  const dates = plot.sparse
    ? (plot.days ?? []).map((d) => addDays(plot.start, d))
    : (plot.values ?? []).map((_v, i) => addDays(plot.start, step * i));
  const along = (series) => (series ? series.map((value, i) => ({ date: dates[i], value })) : null);
  return { points: along(plot.values) ?? [], average: along(plot.averages), baseline: along(plot.baselines) };
}

/**
 * The illness bands (`{ first, last }`, days both included) that reach into `start` … `end`, each with
 * the part the axis draws (`from`, `to`); a band keeps its own days for its words ("8–11 Dec").
 */
export function bandsIn(bands, start, end) {
  return (bands ?? []).filter((b) => b.last >= start && b.first <= end)
    .map((b) => ({ ...b, from: b.first < start ? start : b.first, to: b.last > end ? end : b.last }));
}

/**
 * The Illness card's list (traen/pages/dashboard/illness.py): a group for each year the server counts,
 * newest first, its illnesses under it by their first day's year, each opening its first day's week on
 * the Calendar; then the illnesses whose date was not stated, in a group of their own (`year` null).
 */
export function illnessGroupsOf(plot) {
  const rows = (plot.rows ?? []).map((row) => ({
    ...row, href: row.first_day ? weekHref(mondayOf(row.first_day)) : null,
  }));
  const groups = (plot.years ?? []).map((y) => ({
    ...y, rows: rows.filter((row) => row.first_day && Number(row.first_day.slice(0, 4)) === y.year),
  }));
  const undated = rows.filter((row) => !row.first_day);
  return undated.length ? [...groups, { year: null, illnesses: undated.length, days: 0, rows: undated }] : groups;
}

/** The threshold steps a window from `start` draws: the one in effect at its start, from there. */
export function stepsFrom(steps, start) {
  const before = (steps ?? []).filter((s) => s.date <= start);
  const after = (steps ?? []).filter((s) => s.date > start);
  const held = before.length ? [{ ...before[before.length - 1], date: start }] : [];
  return [...held, ...after];
}

/**
 * The plot a chart draws: the wire's columns read back, cut to `range` (a RangeChip: its key and its
 * start), or whole with none. Every kind not listed is drawn as it comes.
 */
export function plotAt(plot, range = null) {
  const start = range?.start ?? null;
  const from = (rows, key = "start") => (start ? rows.filter((r) => r[key] >= start) : rows);
  switch (plot?.kind) {
    case "week_bars":
      return { ...plot, weeks: from(weeksOf(plot)) };
    case "intensity_weeks":
      return { ...plot, weeks: from(intensityWeeksOf(plot)) };
    case "load_trajectory":
      return {
        ...plot, start: start && start > plot.start ? start : plot.start,
        history: from(loadDaysOf(plot.past), "date"), projection: loadDaysOf(plot.ahead),
      };
    case "trend": {
      // Further back than the readings reach: each week's mean, a week a point, where the plot has them.
      if (start && start < plot.start && plot.weeks) {
        const points = plot.weeks.values
          .map((value, i) => ({ date: addDays(plot.weeks.start, 7 * i), value }))
          .filter((p) => addDays(p.date, 6) >= start); // from the week holding the range's start
        const axisStart = points[0]?.date ?? start;
        return {
          kind: "trend", unit: plot.unit, start: axisStart, end: plot.end, sparse: false, weekly: true,
          weeklyMeans: true, points, average: null, baseline: null,
          illnesses: bandsIn(plot.illnesses, axisStart, plot.end),
        };
      }
      const { points, average, baseline } = trendPointsOf(plot);
      const keep = (series) => (series ? from(series, "date") : null);
      const drawn = keep(points);
      // The week still running is left out at a range that holds a whole week with a reading: one that
      // starts on or before the newest such week (the server's newest_whole_week), as its number is.
      if (plot.newest_whole_week && (start ?? plot.start) <= plot.newest_whole_week && drawn.length) {
        drawn[drawn.length - 1] = { ...drawn[drawn.length - 1], value: null };
      }
      const axisStart = start && start > plot.start ? start : plot.start;
      return {
        kind: "trend", unit: plot.unit, start: axisStart, end: plot.end,
        sparse: plot.sparse, weekly: plot.step === "week",
        points: drawn, average: keep(average), baseline: keep(baseline),
        illnesses: bandsIn(plot.illnesses, axisStart, plot.end),
      };
    }
    case "illnesses":
      return { ...plot, groups: illnessGroupsOf(plot) };
    case "threshold_steps":
      return start && start > plot.start ? { ...plot, start, steps: stepsFrom(plot.steps, start) } : plot;
    case "best_curve": {
      // The chosen range's curve against all time; the chart names the first as the recent one.
      const ranged = plot.curves.filter((c) => c.period !== "all");
      const chosen = ranged.find((c) => c.period === range?.key) ?? ranged[0] ?? null;
      const ever = plot.curves.find((c) => c.period === "all") ?? null;
      return { ...plot, curves: [...(chosen ? [{ ...chosen, period: "recent" }] : []), ...(ever ? [ever] : [])] };
    }
    case "ai_curve":
      return curveFrom(plot, start ?? plot.start);
    case "ai_zones":
      return { ...zonesFrom(plot, start ?? plot.start), tested: stepsFrom(plot.tested, start ?? plot.start) };
    default:
      return plot;
  }
}
