// The AI agents' weekly estimates (traen/schemas/dashboard.py, AiCurvePlot and AiZonesPlot), read back
// from the wire's columns and cut to the range a card shows. An estimate speaks for its week and is held
// to the next one while that comes within six weeks; after a longer silence the line breaks and the band
// ends with its own week, so nothing is drawn where no agent looked.
import { addDays, dayNumber } from "../dates.js";

const HELD_DAYS = 42;

const apart = (from, to) => dayNumber(to) - dayNumber(from);

/**
 * The curve from `start`: each line's `points` ({ date, value, low, high, agents }), and the efforts, each with
 * the estimate it can be held against (`held`), which may be from before `start`.
 */
export function curveFrom(plot, start = plot.start) {
  const lines = plot.lines.map((line) => ({
    anchor: line.anchor, shown: line.shown,
    points: plot.days.map((date, i) => ({
      date, value: line.medians[i], low: line.lows[i], high: line.highs[i], agents: plot.agents[i],
    })),
  }));
  const known = (anchor) => lines.find((l) => l.anchor === anchor)?.points ?? [];
  return {
    ...plot, start,
    lines: lines.map((line) => ({ ...line, points: line.points.filter((p) => p.date >= start) })),
    efforts: plot.efforts.filter((e) => e.date >= start).map((e) => ({ ...e, held: estimateBefore(known(e.anchor), e.date) })),
  };
}

/** A line's points in the runs a stroke may join: a new one after more than six weeks without an estimate. */
export function runsOf(points) {
  const runs = [];
  points.forEach((p, i) => {
    if (i && apart(points[i - 1].date, p.date) <= HELD_DAYS) runs[runs.length - 1].push(p);
    else runs.push([p]);
  });
  return runs;
}

/** Those runs without the weeks of one agent, who had nobody to disagree with: a band reaches none of them. */
export function bandsOf(points) {
  return runsOf(points).flatMap((run) => {
    const bands = [[]];
    for (const p of run) {
      if (p.agents > 1) bands.at(-1).push(p);
      else bands.push([]);
    }
    return bands.filter((band) => band.length);
  });
}

/** The estimate an all-out effort can be held against: the newest from before its day, if it still held. */
export function estimateBefore(points, date) {
  const before = points.filter((p) => p.date < date).at(-1);
  return before && apart(before.date, date) <= HELD_DAYS ? before : null;
}

/**
 * The zones from `start`: `columns`, one a week with an estimate ({ week, from, to, limits }, `to` the first
 * day it no longer stands for, the four limits easiest first).
 */
export function zonesFrom(plot, start = plot.start) {
  const over = addDays(plot.end, 1);
  const columns = plot.weeks.map((week, i) => {
    const next = plot.weeks[i + 1] ?? over;
    return {
      week, from: week < start ? start : week, to: apart(week, next) <= HELD_DAYS ? next : addDays(week, 7),
      limits: plot.limits.map((side) => side[i]),
    };
  });
  return { ...plot, start, columns: columns.filter((c) => c.to > start) };
}
