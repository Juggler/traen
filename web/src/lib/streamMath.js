// Pure helpers for the multi-channel StreamChart (unit-testable; no DOM).

export function channelExtent(series) {
  let lo = Infinity, hi = -Infinity;
  for (const v of series) {
    if (v == null || !isFinite(v)) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return lo === Infinity ? null : [lo, hi];
}

// x values per bin: "time" = bin index × stepS (seconds); "distance" = the
// cumulative distance channel (meters). Falls back to time if distance absent.
export function xAxisValues(channels, mode, stepS) {
  const any = Object.values(channels)[0] ?? [];
  if (mode === "distance" && Array.isArray(channels.distance)) return channels.distance.slice();
  return any.map((_, i) => i * stepS);
}

// Nearest-bin lookup for the crosshair. Returns {index, values:{ch:v}}.
export function sampleAt(channels, xs, xValue) {
  if (!xs.length) return { index: 0, values: {} };
  let index = 0, best = Infinity;
  for (let i = 0; i < xs.length; i++) {
    const d = Math.abs(xs[i] - xValue);
    if (d < best) { best = d; index = i; }
  }
  const values = {};
  for (const [name, series] of Object.entries(channels)) values[name] = series[index] ?? null;
  return { index, values };
}
