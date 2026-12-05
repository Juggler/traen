<script>
  // Multi-channel stream chart: one stacked mini-panel per channel, all sharing
  // a single x-axis (time ↔ distance) and a synchronized crosshair that reads
  // every channel at the hovered bin. Inline SVG, responsive via clientWidth,
  // pointer events (touch included). The crosshair bin lookup lives in streamMath (unit-tested).
  import { channelExtent, xAxisValues, sampleAt } from "../../streamMath.js";
  import { ticks } from "../../stats/scale.js";
  import { hms } from "../../durations.js";
  import { fmtNum, speedText } from "../../units.js";

  let { channels, stepS = 5, sport = "run", mode = "time" } = $props();

  // Heart rate, power and pace or speed take the colours training apps draw them in (red, violet,
  // blue: tokens.css); cadence, elevation and the running dynamics stay in ink. The value beside each
  // caption is text, so it stays in ink too: the line beside it carries the colour.
  const PANELS = $derived([
    { id: "hr", label: "Heart rate", unit: "bpm", color: "var(--stream-hr)", dp: 0 },
    { id: "power", label: "Power", unit: "W", color: "var(--stream-power)", dp: 0 },
    { id: "speed", label: sport === "bike" ? "Speed" : "Pace", color: "var(--stream-speed)", speed: true },
    { id: "cadence", label: "Cadence", unit: sport === "bike" ? "rpm" : "spm", color: "var(--ink-2)", dp: 0 },
    { id: "altitude", label: "Elevation", unit: "m", color: "var(--ink-2)", dp: 0, area: true },
    { id: "gct", label: "Ground contact", unit: "ms", color: "var(--ink-3)", dp: 0 },
    { id: "vertical_oscillation", label: "Vertical osc", unit: "cm", color: "var(--ink-3)", dp: 1 },
    { id: "stride_length", label: "Stride", unit: "cm", color: "var(--ink-3)", dp: 0 },
  ]);

  const active = $derived(
    PANELS.map((p) => ({ ...p, ext: Array.isArray(channels[p.id]) ? channelExtent(channels[p.id]) : null }))
      .filter((p) => p.ext)
  );
  const xs = $derived(xAxisValues(channels, mode, stepS));
  const n = $derived(xs.length);

  let W = $state(680);
  let hoverIdx = $state(null);

  const PAD_L = 42, PAD_R = 10, HEAD = 22, PH = 62, VGAP = 14, AXIS = 20;
  const plotW = $derived(Math.max(10, W - PAD_L - PAD_R));
  const rowH = HEAD + PH + VGAP;
  const totalH = $derived(active.length * rowH + AXIS);

  const xAt = (i) => PAD_L + (n <= 1 ? 0 : (i / (n - 1)) * plotW);
  const yAt = (v, top, ext) => {
    const [lo, hi] = ext;
    const span = hi - lo || 1;
    return top + PH - ((v - lo) / span) * PH;
  };

  function pathFor(series, top, ext) {
    let d = "", pen = false;
    for (let i = 0; i < series.length; i++) {
      const v = series[i];
      if (v == null || !isFinite(v)) { pen = false; continue; }
      const cmd = pen ? "L" : "M";
      d += `${cmd}${xAt(i).toFixed(1)},${yAt(v, top, ext).toFixed(1)} `;
      pen = true;
    }
    return d.trim();
  }

  function areaFor(series, top, ext) {
    const line = pathFor(series, top, ext);
    if (!line) return "";
    // close down to the panel baseline for a soft fill
    const first = series.findIndex((v) => v != null && isFinite(v));
    let last = -1;
    for (let i = series.length - 1; i >= 0; i--) { if (series[i] != null && isFinite(series[i])) { last = i; break; } }
    if (first < 0) return "";
    return `${line} L${xAt(last).toFixed(1)},${(top + PH).toFixed(1)} L${xAt(first).toFixed(1)},${(top + PH).toFixed(1)} Z`;
  }

  const readout = $derived(hoverIdx != null ? sampleAt(channels, xs, xs[hoverIdx]).values : null);
  const fmtVal = (p, v) => {
    if (v == null) return "—";
    if (p.speed) return speedText(v, sport);
    return `${fmtNum(v, p.dp)} ${p.unit}`;
  };
  // Y labels in the panel's own units, at the Stats charts' round steps (stats/scale.js `ticks`) inside
  // the panel's range. Speed is m/s: km/h on a ride; on a run or a swim a bare pace (the header names
  // its unit), its ticks chosen in pace space so they read round (5:00, 5:30).
  // The slow end stops at half the peak speed: a stopped bin (0 m/s) has no pace.
  const PACE_PER = $derived(sport === "swim" ? 100 : 1000);
  const PACE_STEPS = [5, 10, 15, 30, 60, 120, 300, 600];
  function paceTicks(lo, hi) {
    if (!(hi > 0)) return [];
    const fast = PACE_PER / hi;
    const slow = PACE_PER / Math.max(lo, hi / 2);
    const step = PACE_STEPS.find((s) => (slow - fast) / s <= 3) ?? 600;
    const out = [];
    for (let pace = Math.ceil(fast / step - 1e-9) * step; pace <= slow + 1e-9; pace += step) {
      out.push({ v: PACE_PER / pace, label: hms(pace) });
    }
    return out;
  }
  function yTicks(p) {
    const [lo, hi] = p.ext;
    if (p.speed && sport === "bike") {
      return ticks(lo * 3.6, hi * 3.6, 2).map((k) => ({ v: k / 3.6, label: fmtNum(k) }));
    }
    if (p.speed) return paceTicks(lo, hi);
    return ticks(lo, hi, 2).map((v) => ({ v, label: fmtNum(v, p.dp) }));
  }
  const xLabel = (i) => (mode === "time" ? hms(xs[i]) : `${fmtNum(xs[i] / 1000, 1)} km`);

  function onMove(e) {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const frac = (px - PAD_L) / plotW;
    hoverIdx = Math.max(0, Math.min(n - 1, Math.round(frac * (n - 1))));
  }
</script>

<div class="chart" bind:clientWidth={W}>
  {#if !active.length}
    <p class="none serif">No stream channels recorded.</p>
  {:else}
    <svg viewBox="0 0 {W} {totalH}" width={W} height={totalH} role="img" aria-label="Activity streams"
         onpointermove={onMove} onpointerleave={() => (hoverIdx = null)}>
      {#each active as p, k (p.id)}
        {@const top = k * rowH + HEAD}
        <!-- gridlines + y labels -->
        {#each yTicks(p) as t (t.v)}
          <line x1={PAD_L} x2={W - PAD_R} y1={yAt(t.v, top, p.ext)} y2={yAt(t.v, top, p.ext)} class="grid" />
          <text x={PAD_L - 5} y={yAt(t.v, top, p.ext) + 3} class="yl" text-anchor="end">{t.label}</text>
        {/each}
        <!-- header: channel + hovered/summary value -->
        <text x={PAD_L} y={k * rowH + 14} class="cap plabel">{p.label}</text>
        <text x={W - PAD_R} y={k * rowH + 14} class="pval" text-anchor="end">
          {readout ? fmtVal(p, readout[p.id]) : `${fmtVal(p, p.ext[1])} peak`}
        </text>
        {#if p.area}<path d={areaFor(channels[p.id], top, p.ext)} class="area" style="fill:{p.color}" />{/if}
        <path d={pathFor(channels[p.id], top, p.ext)} class="line" style="stroke:{p.color}" />
        {#if hoverIdx != null && channels[p.id][hoverIdx] != null}
          <circle cx={xAt(hoverIdx)} cy={yAt(channels[p.id][hoverIdx], top, p.ext)} r="3" style="fill:{p.color}" />
        {/if}
      {/each}
      <!-- shared crosshair -->
      {#if hoverIdx != null}
        <line x1={xAt(hoverIdx)} x2={xAt(hoverIdx)} y1={HEAD - 6} y2={active.length * rowH} class="cross" />
        <text x={Math.min(Math.max(xAt(hoverIdx), PAD_L + 16), W - PAD_R - 16)} y={active.length * rowH + 14}
              class="xhover" text-anchor="middle">{xLabel(hoverIdx)}</text>
      {/if}
      <!-- x axis end labels -->
      <text x={PAD_L} y={active.length * rowH + 14} class="xl">{xLabel(0)}</text>
      <text x={W - PAD_R} y={active.length * rowH + 14} class="xl" text-anchor="end">{xLabel(n - 1)}</text>
    </svg>
  {/if}
</div>

<style>
  /* A vertical swipe scrolls the page; a horizontal one scrubs the crosshair. */
  .chart { width: 100%; touch-action: pan-y; }
  .none { color: var(--ink-3); padding: 12px 0; }
  svg { display: block; width: 100%; height: auto; }
  .grid { stroke: var(--divider); stroke-width: 1; }
  .line { fill: none; stroke-width: 1.6; }
  .area { opacity: 0.08; stroke: none; }
  .yl { font: 500 8.5px var(--font-mono); fill: var(--ink-3); }
  .xl, .xhover { font: 500 9px var(--font-mono); fill: var(--ink-3); }
  .xhover { fill: var(--ink-1); }
  /* The panel's caption is the shared one (app.css .cap); SVG text paints its colour as its fill. */
  .plabel { fill: currentColor; }
  .pval { font: 700 11px var(--font-ui); fill: var(--ink-0); }
  .cross { stroke: var(--ink-3); stroke-width: 1; stroke-dasharray: 3 3; }
</style>
