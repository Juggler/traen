// Label, tick and grid placement for the Stats charts: pure geometry, no DOM, so
// each rule is unit-tested rather than eyeballed per screen size.

import { MON, dayNumber } from "../dates.js";
import { hm } from "../durations.js";
import { total, whole } from "../units.js";
import { niceDomain, niceStep, ticks } from "./scale.js";

/**
 * Choose how a calendar of `weeks` week-columns is cut into stacked strips: the
 * strip count (1..maxStrips) whose square cell is largest while every strip fits
 * `width` and all of them together fit `height`. Ties go to fewer strips.
 * Returns { strips, cols, cell } (cell in whole px, at least minCell), or null
 * when there is nothing to lay out or no room yet.
 */
export function heatmapLayout(weeks, width, height, {
  gap = 3, labelW = 34, monthH = 18, stripGap = 12, legendH = 24, maxCell = 18, minCell = 4, maxStrips = 4,
} = {}) {
  if (!weeks || width <= 0 || height <= 0) return null;
  let best = null;
  for (let strips = 1; strips <= maxStrips; strips++) {
    const cols = Math.ceil(weeks / strips);
    const byW = (width - labelW - gap * (cols - 1)) / cols;
    const byH = (height - legendH - strips * monthH - (strips - 1) * stripGap - strips * 6 * gap) / (7 * strips);
    const cell = Math.floor(Math.min(byW, byH, maxCell));
    if (!best || cell > best.cell) best = { strips, cols, cell };
  }
  return { ...best, cell: Math.max(minCell, best.cell) };
}

/**
 * A heatmap strip's month row: one label per week column, the month's name where it changes, blank
 * otherwise. A name runs on over the next columns, so one with a neighbour closer than `span` columns
 * gives way to it: at a strip's start, the month about to end.
 */
export function monthRow(firstDays, span = 3) {
  const labels = [];
  let prev = -1;
  for (const iso of firstDays) {
    const month = iso ? Number(iso.slice(5, 7)) - 1 : prev;
    labels.push(iso && month !== prev ? MON[month] : "");
    prev = month;
  }
  labels.forEach((label, i) => {
    if (label && labels.slice(i + 1, i + span).some(Boolean)) labels[i] = "";
  });
  return labels;
}

/** Whether the segment a→b crosses or touches the box (Liang–Barsky clipping). */
export function segmentHitsBox([x1, y1], [x2, y2], box) {
  let t0 = 0;
  let t1 = 1;
  const dx = x2 - x1;
  const dy = y2 - y1;
  const edges = [[-dx, x1 - box.left], [dx, box.right - x1], [-dy, y1 - box.top], [dy, box.bottom - y1]];
  for (const [p, q] of edges) {
    if (p === 0) {
      if (q < 0) return false;
      continue;
    }
    const t = q / p;
    if (p < 0) {
      if (t > t1) return false;
      if (t > t0) t0 = t;
    } else {
      if (t < t0) return false;
      if (t < t1) t1 = t;
    }
  }
  return true;
}

/**
 * Place value labels clear of the data. `items`, in priority order, each carry
 * `candidates`: boxes { left, top, width, height, ... } to try in order. A label
 * takes the first candidate whose box (grown by `pad`) stays inside `bounds`,
 * crosses no segment of any polyline in `lines`, covers no marker in `points`
 * ([x, y, r], a circle), and meets no label placed before it nor any box in
 * `taken`; a label with no such candidate is left out. Returns the placed labels:
 * item and candidate merged.
 */
export function placeLabels(items, { lines = [], points = [], taken = [], bounds = null, pad = 1.5 } = {}) {
  const placed = [];
  // `taken`: boxes { left, right, top, bottom } of labels already drawn by another rule, kept clear too.
  const meets = (q, box) => q.left < box.right && q.right > box.left && q.top < box.bottom && q.bottom > box.top;
  // A marker is round: a box diagonal to it clears it once its nearest corner is r away, so a label
  // can sit above-left of a dot rather than only beside or under it.
  const covers = ([x, y, r = 4], box) => {
    const dx = Math.max(box.left - x, 0, x - box.right);
    const dy = Math.max(box.top - y, 0, y - box.bottom);
    return dx * dx + dy * dy < r * r;
  };
  for (const item of items) {
    for (const c of item.candidates ?? []) {
      const box = { left: c.left - pad, right: c.left + c.width + pad, top: c.top - pad, bottom: c.top + c.height + pad };
      if (bounds && (box.left < bounds.left || box.right > bounds.right || box.top < bounds.top || box.bottom > bounds.bottom)) continue;
      if (lines.some((line) => line.some((pt, i) => i > 0 && segmentHitsBox(line[i - 1], pt, box)))) continue;
      if (points.some((p) => covers(p, box))) continue;
      if (taken.some((q) => meets(q, box)) || placed.some((q) => meets(q.box, box))) continue;
      placed.push({ ...item, ...c, box });
      break;
    }
  }
  return placed;
}

/**
 * Axis ticks for a pace axis whose domain is in speeds (m/s): whole paces per `per` metres, on the
 * smallest round step that gives at most `count` ticks, returned as speeds, fastest last. A span too
 * narrow to hold a round pace at all keeps its two ends.
 */
export function paceTicks(slow, fast, count = 4, per = 1000) {
  if (!(slow > 0 && fast > slow)) return [];
  const lo = per / fast; // seconds, the fast end
  const hi = per / slow;
  const held = (s) => Math.floor(hi / s) - Math.ceil(lo / s) + 1;
  const step = [1, 2, 5, 10, 15, 20, 30, 60, 120].find((s) => held(s) >= 1 && held(s) <= count);
  if (!step) return [slow, fast];
  const out = [];
  for (let s = Math.ceil(lo / step) * step; s <= hi; s += step) out.push(per / s);
  return out.reverse();
}

/**
 * Vertical labels (a line's end label) that must not overlap: sorted top to
 * bottom, each is pushed down until it sits at least `minGap` px below the one
 * above it (a 12px label's box is about 15px tall), then back up where the last
 * would pass `bottom`. Returns new items with the adjusted `y`.
 */
export function spreadLabels(items, { minGap = 15, bottom = Infinity } = {}) {
  const out = [...items].sort((a, b) => a.y - b.y).map((item) => ({ ...item }));
  for (let k = 1; k < out.length; k++) {
    if (out[k].y - out[k - 1].y < minGap) out[k].y = out[k - 1].y + minGap;
  }
  for (let k = out.length - 1, most = bottom; k >= 0 && out[k].y > most; k--, most -= minGap) out[k].y = most;
  return out;
}

/**
 * Year over year's names at its lines' ends, no name on another. `priors` hold each earlier year's
 * { year, x, y }, its line's last point: its name starts just past it, the names pushed apart where the
 * lines finish close together (spreadLabels). `current` holds this year's end dot { year, x, y }, or is
 * null: its name goes on the first side clear of every polyline in `lines`, the dot and every earlier
 * year's name: above-left (the drafted weeks run on to the right), below-left, then the right. Early in
 * January every line starts under it: then the first side clear of the dot and the names, its halo
 * keeping it legible, and no name if none is. `charW` and `nowCharW` are a name's width per figure at
 * the caption size: 600 weight for the earlier years, 800 for this year's (measured in Chromium: 28 and
 * 32 px for four figures). Returns { priors: [{ year, x, y }], current: { x, y, anchor, ... } | null },
 * in SVG baselines.
 */
export function yearEndLabels({ priors, current, lines = [], bounds, charW = 7, nowCharW = 8 }) {
  const placedPriors = spreadLabels(priors.map((p) => ({ ...p, x: p.x + 4, y: p.y + 4 })));
  if (!current) return { priors: placedPriors, current: null };
  // A name's box: 14 px tall, its baseline 11 px under its top.
  const taken = placedPriors.map((p) => {
    const width = String(p.year).length * charW;
    return { left: p.x, right: p.x + width, top: p.y - 11, bottom: p.y + 3 };
  });
  const { x: px, y: py } = current;
  const width = String(current.year).length * nowCharW;
  const at =(xAt, baseline, anchor) => ({
    x: xAt, y: baseline, anchor, width, height: 14, top: baseline - 11, left: anchor === "end" ? xAt - width : xAt,
  });
  const candidates = [at(px - 6, py - 9, "end"), at(px - 6, py + 18, "end"), at(px + 6, py - 9, "start"), at(px + 6, py + 18, "start")];
  const points = [[px, py, 5]];
  const [placed] = placeLabels([{ candidates }], { lines, points, taken, bounds });
  return { priors: placedPriors, current: placed ?? placeLabels([{ candidates }], { points, taken, bounds })[0] ?? null };
}

/**
 * How wide a tick label at the caption size (12 px) is taken to be, per character. Measured in Archivo:
 * a figure is 7 px, a month's name 7 to 8 px a letter ("Nov" 23 px), the current day's "Today" in bold
 * 35 px. At 6.4 (an older, smaller caption) "Nov" ran into "Today" on the weekly load's year once the
 * day fell early in December (CI, 2026-12-03).
 */
const CHAR_W = 7.6;

/**
 * X-axis labels that never collide and never leave the plot. `items`, most important first, each hold
 * { x, text }. A label centres on its x, or hugs the edge it would otherwise cross, and one that would
 * come within `gap` px of a label placed before it is dropped. Returned left to right, each with its
 * `anchor` for SVG ("start", "middle" or "end") and its own `x`.
 */
export function thinLabels(items, { left, right, gap = 4, charW = CHAR_W } = {}) {
  const placed = [];
  for (const item of items) {
    const width = item.text.length * charW;
    let from = item.x - width / 2;
    let anchor = "middle";
    let x = item.x;
    if (from < left) { from = left; anchor = "start"; x = left; }
    if (from + width > right) { from = right - width; anchor = "end"; x = right; }
    if (from < left) continue; // wider than the axis itself
    const to = from + width;
    if (placed.some((p) => p.from - gap < to && p.to + gap > from)) continue;
    placed.push({ ...item, x, anchor, from, to });
  }
  return placed.sort((a, b) => a.from - b.from);
}

/** A date axis's candidate labels: each month's first day that lies on it, the year's on 1 January. */
export function monthItems(ticksOnAxis, x) {
  return ticksOnAxis.map((m) => ({ x: x(m.iso), text: m.month === 0 ? String(m.year) : MON[m.month] }));
}

/**
 * A week axis's candidate labels: a month's name at the first week whose Monday falls in it, the
 * year's for January. `starts` holds the weeks' Mondays, `center` places week i. A first month with
 * under `span` weeks on the axis gives way to the next.
 */
export function weekMonthItems(starts, center, span = 3) {
  const changes = [];
  let prev = -1;
  starts.forEach((iso, i) => {
    const month = Number(iso.slice(5, 7)) - 1;
    if (month !== prev) changes.push({ i, text: month === 0 ? iso.slice(0, 4) : MON[month] });
    prev = month;
  });
  if (changes.length > 1 && changes[1].i - changes[0].i < span) changes.shift();
  return changes.map(({ i, text }) => ({ x: center(i), text }));
}

/**
 * The least a y-axis spans in a unit, so a day-to-day wobble does not fill the chart (chart rule 8):
 * 10 bpm, 20 ms, 6 kg (the design record's ±3 kg around the mean), 2 h. Null for other units.
 */
export const MIN_SPAN = { bpm: 10, ms: 20, kg: 6, h: 2 };
export function minRange(values, unit) {
  const span = MIN_SPAN[unit];
  const read = (values ?? []).filter((v) => v != null && Number.isFinite(v));
  if (!span || !read.length) return {};
  const lo = Math.min(...read);
  const hi = Math.max(...read);
  if (hi - lo >= span) return {};
  // The bounds land on the axis's own step (10 bpm, 10 ms, 1 kg, 1 h), so its ticks fall evenly.
  const step = 10 ** Math.floor(Math.log10(span));
  const mid = (lo + hi) / 2;
  return { min: Math.floor((mid - span / 2) / step) * step, max: Math.ceil((mid + span / 2) / step) * step };
}

/**
 * A trend's y-axis: { domain, ticks, tick } from every value it draws, spanning at least the unit's
 * `minRange`, on round steps, with as many decimals on its labels as those steps need.
 */
export function trendAxis(values, unit, count = 3) {
  const read = values.filter((v) => v != null && Number.isFinite(v));
  if (!read.length) return { domain: [0, 1], ticks: [], tick: String };
  const { min = Math.min(...read), max = Math.max(...read) } = minRange(read, unit);
  const domain = niceDomain(min, max, { count });
  // A nice domain can hold more ticks than asked for: a coarser step, until it holds a plot's few.
  let held = count;
  while (held > 1 && ticks(domain[0], domain[1], held).length > count + 1) held -= 1;
  const step = niceStep(domain[1] - domain[0], held);
  const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  return {
    domain,
    ticks: ticks(domain[0], domain[1], held),
    tick: (v) => v.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits }),
  };
}

const MINUTE_STEPS = [15, 30, 60];

/** An axis from zero in steps of `step` to the first past `top`: { name, domain, ticks, tick, value }. */
function boundedAxis(top, step, name, tick, value) {
  const end = Math.max(step, Math.ceil(top / step - 1e-9) * step);
  const out = [];
  for (let v = 0; v <= end + 1e-9; v += step) out.push(Number(v.toFixed(6)));
  return { name, domain: [0, end], ticks: out, tick, value };
}

/** An axis tick's number, with a thousands separator: "12,000", "0.5". */
export const plain = (v) => v.toLocaleString("en-GB");

/**
 * The y-axis of a week's bars, by the plot's unit: { name, domain, ticks, tick, value }, with the domain
 * and ticks in the plot's own unit, `tick` writing a tick and `value` a tooltip's reading. Load is plain;
 * sessions are whole; hours read as hours; minutes read as hours from two of them, where an axis of
 * "420" says less than "7"; a distance reads in tenths under 10 km, where a swim's week lives.
 */
export function weekAxis(unit, peak) {
  const top = Math.max(peak, 0);
  const bounded = (step, name, tick, value) => boundedAxis(top, step, name, tick, value);
  switch (unit) {
    case "sessions": {
      const step = Math.max(1, niceStep(Math.max(top, 1), 3));
      return bounded(step, "sessions", String, (v) => String(Math.round(v)));
    }
    case "h": {
      return bounded(niceStep(Math.max(top, 1), 3), "h", String, (v) => hm(v * 60));
    }
    case "min": {
      if (top >= 120) {
        // In steps of whole hours, drawn on the plot's minutes.
        const hours = Math.max(1, niceStep(top / 60, 3));
        return bounded(hours * 60, "h", (v) => String(v / 60), hm);
      }
      const step = MINUTE_STEPS.find((s) => Math.ceil(top / s - 1e-9) <= 4) ?? 60;
      return bounded(step, "min", String, hm);
    }
    case "km": {
      return bounded(niceStep(Math.max(top, 1), 3), "km", plain, (v) => total(v, "km"));
    }
    default: {
      return bounded(niceStep(Math.max(top, 1), 3), unit, plain, (v) => `${whole(v)} ${unit}`);
    }
  }
}

/**
 * The y-axis of a year's or a month's totals (Year by year, Months by year), as weekAxis gives one,
 * each reading said as the card's sentence says a total: "312 h", "1,204 km", "4,210 TSS".
 */
export function totalAxis(unit, peak) {
  const top = Math.max(peak, 0);
  return boundedAxis(top, niceStep(Math.max(top, 1), 3), unit, plain, (v) => total(v, unit));
}

/** A week's mark on the axis: where the day `today` falls inside its bar, from its Monday `start`. */
export function dayWithinWeek(today, start) {
  return Math.min(1, Math.max(0, (dayNumber(today) - dayNumber(start) + 0.5) / 7));
}

/**
 * A threshold's step line as pieces: each usable step holds from its date to the next step's (the last to
 * `end`), and a riser joins it to the next where both have a value. A step with no value breaks the line.
 */
export function thresholdPieces(steps, end) {
  const pieces = [];
  (steps ?? []).forEach((step, i) => {
    if (step.value == null) return;
    const next = steps[i + 1];
    pieces.push({
      from: step.date, to: next ? next.date : end, value: step.value, status: step.status,
      riseTo: next && next.value != null ? next.value : null,
    });
  });
  return pieces;
}
