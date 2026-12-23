// The arithmetic of a recording's chart (StreamChart): pure, no DOM.

const real = (v) => v != null && Number.isFinite(v);

/** The least and the greatest of a series, null where it holds no number. */
export function channelExtent(series) {
  let lo = Infinity, hi = -Infinity;
  for (const v of series) {
    if (!real(v)) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return lo === Infinity ? null : [lo, hi];
}

/**
 * A series as `count` means, one for each stretch of it, so a long recording draws as many points as the
 * chart has room for and a second's spike no longer hides the effort under it. A stretch with no reading
 * (a pause) stays null, and the line breaks there. A series no longer than `count` is drawn as recorded.
 */
export function bucketMeans(series, count) {
  if (!(count > 0) || series.length <= count) return series.slice();
  const out = [];
  for (let b = 0; b < count; b += 1) {
    const [from, to] = [Math.floor((b * series.length) / count), Math.floor(((b + 1) * series.length) / count)];
    let sum = 0, n = 0;
    for (let i = from; i < to; i += 1) if (real(series[i])) { sum += series[i]; n += 1; }
    out.push(n ? sum / n : null);
  }
  return out;
}

/**
 * The range a panel draws: the points', the targets' among them, and a little air. `share` leaves out that
 * share of the slowest points (a stop at a crossing is a pace of an hour a kilometre, and drew the run as
 * a line along the top); they are drawn on the floor. `zero` starts at nothing, as power does.
 */
export function panelRange(points, { targets = [], share = 0, zero = false } = {}) {
  const known = points.filter(real).sort((a, b) => a - b);
  if (!known.length) return null;
  const marks = targets.filter(real);
  let lo = Math.min(known[Math.floor(known.length * share)], ...marks);
  let hi = Math.max(known.at(-1), ...marks);
  const air = (hi - lo || Math.abs(hi) || 1) * 0.06;
  lo = zero ? 0 : lo - air;
  hi += air;
  return [lo, hi];
}

/** The time axis: round marks, at most `most` of them after the start, in seconds. */
export function timeTicks(total, most) {
  const STEPS = [60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 10800];
  const step = STEPS.find((s) => total / s <= most) ?? STEPS.at(-1);
  const out = [];
  for (let t = 0; t < total - step * 0.4; t += step) out.push(t);
  return out;
}
