// The Stats chart kit's geometry: scales, ticks and paths, as plain functions.
//
// The kit draws in SVG user units equal to CSS pixels (a chart measures its own
// box), so text stays crisp and a mark keeps its size at every card width. Every
// chart rule (DESIGN.md) that geometry can enforce lives here, once:
// straight segments only (no smoothing), a gap in the data breaks the line, and
// a point with no neighbour is reported so the chart can draw it as a dot.
import { dayNumber } from "../dates.js";

const DAY_MS = 86_400_000;

/**
 * The shade of a share `t` (0 to 1) of a scale's top: the ramp token (--ramp, each palette's own) mixed
 * into the card from 14 % to 90 %, Consistency's and Months by year's one ramp. Not the accent, which
 * marks a chart's one highlight.
 */
export function rampShade(t) {
  const share = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0));
  return `color-mix(in srgb, var(--ramp) ${Math.round(14 + 76 * share)}%, var(--surface))`;
}

/** The ISO date for a `dayNumber` (dates.js). */
export function isoFromDay(n) {
  return new Date(n * DAY_MS).toISOString().slice(0, 10);
}

/**
 * The 1-2-5 step nearest span / count, so ticks land on round numbers. The
 * thresholds are the geometric midpoints between steps (√2, √10, √50), which
 * picks the nearest nice step rather than always rounding up.
 */
export function niceStep(span, count = 5) {
  if (!(span > 0) || !(count > 0)) return 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const err = raw / mag;
  const factor = err >= Math.sqrt(50) ? 10 : err >= Math.sqrt(10) ? 5 : err >= Math.SQRT2 ? 2 : 1;
  return factor * mag;
}

/**
 * A domain widened to whole steps. `zero` pulls the domain to include 0 (bars
 * must start at zero); a flat or empty domain still gets a usable span.
 */
export function niceDomain(min, max, { count = 4, zero = false } = {}) {
  let lo = Number.isFinite(min) ? min : 0;
  let hi = Number.isFinite(max) ? max : 1;
  if (zero) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
  if (hi === lo) { hi = lo + (lo === 0 ? 1 : Math.abs(lo) * 0.1); }
  const step = niceStep(hi - lo, count);
  return [Math.floor(lo / step + 1e-9) * step, Math.ceil(hi / step - 1e-9) * step];
}

/** The round values from lo to hi, inclusive, at a nice step; a flat domain's one tick is its value. */
export function ticks(lo, hi, count = 4) {
  if (lo === hi) return Number.isFinite(lo) ? [lo] : [];
  const step = niceStep(hi - lo, count);
  const out = [];
  const first = Math.ceil(lo / step - 1e-9) * step;
  for (let v = first; v <= hi + step * 1e-9; v += step) out.push(Number(v.toFixed(10)));
  return out;
}

/** A linear map from [d0, d1] onto [r0, r1]; a flat domain maps to the middle. */
export function linear([d0, d1], [r0, r1]) {
  const span = d1 - d0;
  const f = (v) => (span === 0 ? (r0 + r1) / 2 : r0 + ((v - d0) / span) * (r1 - r0));
  f.invert = (px) => (r1 === r0 ? d0 : d0 + ((px - r0) / (r1 - r0)) * span);
  f.domain = [d0, d1];
  f.range = [r0, r1];
  return f;
}

/** A log10 map, for durations and distances on a best-effort curve. */
export function log10([d0, d1], [r0, r1]) {
  const l0 = Math.log10(d0);
  const l1 = Math.log10(d1);
  const inner = linear([l0, l1], [r0, r1]);
  const f = (v) => inner(Math.log10(v));
  f.invert = (px) => 10 ** inner.invert(px);
  f.domain = [d0, d1];
  f.range = [r0, r1];
  return f;
}

/** A date scale over ISO dates, by whole days. */
export function time([isoStart, isoEnd], range) {
  const d0 = dayNumber(isoStart);
  const d1 = dayNumber(isoEnd);
  const inner = linear([d0, d1], range);
  const f = (iso) => inner(dayNumber(iso));
  f.invert = (px) => isoFromDay(Math.round(inner.invert(px)));
  // The width of n days, from the slope — not inner(n) − inner(0), which loses
  // precision this far from the domain.
  f.days = (n) => (d1 === d0 ? 0 : Math.abs((n * (range[1] - range[0])) / (d1 - d0)));
  f.domain = [isoStart, isoEnd];
  f.range = range;
  return f;
}

/**
 * The first day of each month inside [isoStart, isoEnd], thinned so labels are at
 * least `minGap` px apart on `scale`. Each tick: { iso, month (0–11), year }. The
 * thinning keeps whole steps of the calendar (every 2, 3, 4, 6 or 12 months from
 * January), so a January, which names its year, is always among the months kept and
 * a two-year axis says which year it is in.
 */
export function monthTicks(isoStart, isoEnd, scale = null, minGap = 0) {
  const out = [];
  let y = Number(isoStart.slice(0, 4));
  let m = Number(isoStart.slice(5, 7)) - 1;
  if (Number(isoStart.slice(8, 10)) > 1) m += 1;
  for (;;) {
    if (m > 11) { m = 0; y += 1; }
    const iso = `${y}-${String(m + 1).padStart(2, "0")}-01`;
    if (iso > isoEnd) break;
    out.push({ iso, month: m, year: y });
    m += 1;
  }
  if (!scale || !minGap || out.length < 2) return out;
  const gap = Math.abs(scale(out[1].iso) - scale(out[0].iso));
  const need = Math.max(1, Math.ceil(minGap / Math.max(gap, 1)));
  const every = [1, 2, 3, 4, 6, 12].find((n) => n >= need) ?? 12;
  return out.filter((t) => t.month % every === 0);
}

/**
 * Even slots for n categories (weeks, days) across [r0, r1]. `gap` is the space
 * between neighbouring bars in px (the 2px surface spacer at minimum); a bar is
 * never wider than `maxWidth`, and the slot's leftover is air.
 */
export function slots(n, [r0, r1], gap = 2, maxWidth = Infinity) {
  const count = Math.max(n, 1);
  const step = (r1 - r0) / count;
  const width = Math.min(Math.max(step - gap, 1), maxWidth);
  return {
    step,
    width,
    x: (i) => r0 + i * step + (step - width) / 2,
    center: (i) => r0 + i * step + step / 2,
    index: (px) => Math.min(count - 1, Math.max(0, Math.floor((px - r0) / step))),
  };
}

/**
 * A straight-segment path through points [{x, y}] where y may be null. A null
 * breaks the line; nothing is interpolated. Returns { d, isolated }, where
 * `isolated` lists the points with no drawable neighbour, so the caller draws
 * each as a dot instead of losing it.
 */
export function segments(points) {
  let d = "";
  const isolated = [];
  let run = [];
  const flush = () => {
    if (run.length === 1) isolated.push(run[0]);
    else if (run.length > 1) {
      d += run.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join("");
    }
    run = [];
  };
  for (const p of points) {
    if (p == null || p.y == null || !Number.isFinite(p.y)) flush();
    else run.push(p);
  }
  flush();
  return { d, isolated };
}

/** An SVG path for a bar with rounded top corners only (the data end), anchored at the baseline. */
export function barPath(x, width, yBase, yTop, radius = 3) {
  const h = yBase - yTop;
  if (!(h > 0) || !(width > 0)) return "";
  const r = Math.min(radius, width / 2, h);
  return (
    `M${x.toFixed(1)},${yBase.toFixed(1)}` +
    `V${(yTop + r).toFixed(1)}` +
    `Q${x.toFixed(1)},${yTop.toFixed(1)} ${(x + r).toFixed(1)},${yTop.toFixed(1)}` +
    `H${(x + width - r).toFixed(1)}` +
    `Q${(x + width).toFixed(1)},${yTop.toFixed(1)} ${(x + width).toFixed(1)},${(yTop + r).toFixed(1)}` +
    `V${yBase.toFixed(1)}Z`
  );
}
