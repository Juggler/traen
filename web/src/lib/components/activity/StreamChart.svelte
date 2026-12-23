<script>
  // A recording's channels over its time, one panel each on one axis, with a crosshair that reads them all
  // at one moment. What the session is judged on is drawn tall: the output (power on a ride that has it,
  // else speed or pace) and heart rate; elevation, cadence and the rest are strips under them.
  //
  // `parts` are the session's own marks (`recordingView.effortTable`'s parts and `labels`): an effort is a
  // light band through the tall panels under its number in the table, and a target is drawn where it was
  // asked, on the channel it was asked in: a line for a value, a tinted band for a range. The chart is the
  // answer to "where did it go off", so the plan and the ride share one drawing.
  //
  // Each panel draws the mean of a pixel or two (streamMath's `bucketMeans`), straight between them, and
  // the crosshair reads the point it stands on, so the number is the line's. At rest a panel says its unit
  // and no figure: the session's averages and maxima are the watch's own (the card, Figures), and one
  // worked out here from the stored samples would stand beside them and differ.
  import { bucketMeans, channelExtent, panelRange, timeTicks } from "../../streamMath.js";
  import { ticks } from "../../stats/scale.js";
  import { hms } from "../../durations.js";
  import { fmtNum, speedText } from "../../units.js";
  import { targetText } from "../../recordingView.js";

  let { channels, stepS = 5, sport = "run", parts = [], labels = {} } = $props();

  const PAD_L = 38, PAD_R = 8, HEAD = 22, GAP = 14, AXIS = 20, MARKS = 14;
  const TALL = 84, STRIP = 36;

  // Heart rate, power and pace or speed take the colours training apps draw them in (red, violet,
  // blue: tokens.css); the rest stay in ink. A value is text, so it stays in ink: the line beside it
  // carries the colour.
  const PANELS = $derived.by(() => {
    const powered = sport === "bike" && Array.isArray(channels.power);
    const speed = { id: "speed", label: sport === "bike" ? "Speed" : "Pace", unit: { bike: "km/h", swim: "/100 m" }[sport] ?? "/km", color: "var(--stream-speed)", speed: true, share: 0.04 };
    const power = { id: "power", label: "Power", unit: "W", color: "var(--stream-power)", zero: true };
    const hr = { id: "hr", label: "Heart rate", unit: "bpm", color: "var(--stream-hr)", tall: true };
    return [
      ...(powered ? [{ ...power, tall: true }, hr, { ...speed, share: 0 }] : [{ ...speed, tall: true }, hr, power]),
      { id: "altitude", label: "Elevation", unit: "m", color: "var(--ink-2)", area: true },
      { id: "cadence", label: "Cadence", unit: sport === "bike" ? "rpm" : "spm", color: "var(--ink-2)", share: 0.04 },
      { id: "gct", label: "Ground contact", unit: "ms", color: "var(--ink-2)", share: 0.02 },
      { id: "vertical_oscillation", label: "Vertical oscillation", unit: "cm", color: "var(--ink-2)", dp: 1, share: 0.02 },
      { id: "stride_length", label: "Stride length", unit: "cm", color: "var(--ink-2)", share: 0.02 },
    ].filter((p) => Array.isArray(channels[p.id]) && channelExtent(channels[p.id]));
  });

  let W = $state(680);
  let hover = $state(null); // the point under the crosshair
  const plotW = $derived(Math.max(10, W - PAD_L - PAD_R));
  const bins = $derived(Math.max(0, ...PANELS.map((p) => channels[p.id].length)));
  const total = $derived(bins * stepS);
  const count = $derived(Math.min(bins, Math.floor(plotW / 1.5)));
  const metres = $derived(Array.isArray(channels.distance) ? bucketMeans(channels.distance, count) : null);

  const efforts = $derived(parts.filter((p) => p.kind === "effort" && p.start_s != null));
  const xOf = (s) => PAD_L + (Math.min(Math.max(s, 0), total) / (total || 1)) * plotW;
  const xAt = (i) => PAD_L + ((i + 0.5) / (count || 1)) * plotW;
  // The numbers over the efforts, where they have room beside one another.
  const marked = $derived(efforts.length > 0 && efforts.every((p, i) => !i
    || (xOf(p.start_s) + xOf(p.end_s)) / 2 - (xOf(efforts[i - 1].start_s) + xOf(efforts[i - 1].end_s)) / 2 >= 12));

  const panels = $derived.by(() => {
    let y = marked ? MARKS : 0;
    return PANELS.map((p) => {
      const h = p.tall ? TALL : STRIP;
      const asked = p.tall ? parts.filter((x) => x.start_s != null && x.target?.channel === p.id) : [];
      const points = bucketMeans(channels[p.id], count);
      const bounds = asked.flatMap((x) => [x.target.value, x.target.low || null, x.target.high]);
      const range = panelRange(points, { targets: bounds, share: p.share, zero: p.zero });
      const top = y + HEAD;
      y = top + h + GAP;
      return { ...p, h, top, points, range, asked };
    });
  });
  const foot = $derived(panels.length ? panels.at(-1).top + panels.at(-1).h : 0);

  const yOf = (p, v) => p.top + p.h - ((Math.min(Math.max(v, p.range[0]), p.range[1]) - p.range[0]) / (p.range[1] - p.range[0] || 1)) * p.h;

  /** The panel's line, broken where nothing was recorded; `area` closes each piece to its floor. */
  function pathFor(p, area = false) {
    let d = "", from = null;
    const close = (i) => { if (area && from != null) d += `L${xAt(i).toFixed(1)},${p.top + p.h} L${xAt(from).toFixed(1)},${p.top + p.h} Z `; };
    p.points.forEach((v, i) => {
      if (v == null || !Number.isFinite(v)) { if (from != null) close(i - 1); from = null; return; }
      d += `${from == null ? "M" : "L"}${xAt(i).toFixed(1)},${yOf(p, v).toFixed(1)} `;
      if (from == null) from = i;
    });
    if (from != null) close(p.points.length - 1);
    return d.trim();
  }

  /** What a panel was asked, for its name: the one target of its parts, or nothing where they differ. */
  function askedText(p) {
    const said = new Set(p.asked.map((x) => targetText(x.target, sport)));
    return said.size === 1 ? [...said][0] : null;
  }
  const fmt = (p, v) => (v == null ? "—" : p.speed ? speedText(v, sport) : `${fmtNum(v, p.dp)} ${p.unit}`);

  // Y labels in the panel's own units at round steps. Speed is m/s: km/h on a ride; on a run or a swim a
  // pace, its marks chosen in pace so they read round (5:00, 5:30).
  const PACE_PER = $derived(sport === "swim" ? 100 : 1000);
  const PACE_STEPS = [5, 10, 15, 30, 60, 120, 300, 600];
  function paceTicks([lo, hi]) {
    const fast = PACE_PER / hi;
    const slow = PACE_PER / Math.max(lo, hi / 3);
    const step = PACE_STEPS.find((s) => (slow - fast) / s <= 3.2) ?? 600;
    const out = [];
    for (let at = Math.ceil(fast / step - 1e-9) * step; at <= slow + 1e-9; at += step) out.push({ v: PACE_PER / at, label: hms(at) });
    return out;
  }
  function yTicks(p) {
    const count = p.tall ? 3 : 2;
    if (p.speed && sport === "bike") return ticks(p.range[0] * 3.6, p.range[1] * 3.6, count).map((k) => ({ v: k / 3.6, label: fmtNum(k) }));
    if (p.speed) return paceTicks(p.range);
    return ticks(p.range[0], p.range[1], count).map((v) => ({ v, label: fmtNum(v) }));
  }
  const xTicks = $derived(timeTicks(total, Math.max(2, Math.floor(plotW / 62))));
  const moment = $derived(hover == null ? null
    : [hms(((hover + 0.5) / count) * total), metres?.[hover] != null && sport !== "swim" ? `${fmtNum(metres[hover] / 1000, 1)} km` : null]
      .filter(Boolean).join(" · "));

  function onMove(e) {
    const rect = e.currentTarget.getBoundingClientRect();
    const at = Math.floor(((e.clientX - rect.left - PAD_L) / plotW) * count);
    hover = Math.max(0, Math.min(count - 1, at));
  }
  const told = $derived(`${panels.map((p) => p.label.toLowerCase()).join(", ")} over ${hms(total)}`
    + (efforts.length ? `, ${efforts.length} ${efforts.length === 1 ? "effort" : "efforts"} marked` : ""));
</script>

<div class="chart" bind:clientWidth={W}>
  {#if panels.length}
    <svg viewBox="0 0 {W} {foot + AXIS}" width={W} height={foot + AXIS} role="img" aria-label="The recording: {told}"
         onpointermove={onMove} onpointerdown={onMove} onpointerleave={() => (hover = null)}>
      {#if marked}
        {#each efforts as p (p.id)}
          <text x={(xOf(p.start_s) + xOf(p.end_s)) / 2} y="11" class="mark" text-anchor="middle">{labels[p.id]}</text>
        {/each}
      {/if}
      {#each panels as p (p.id)}
        {#if p.tall}
          {#each efforts as e (e.id)}
            <rect x={xOf(e.start_s)} width={Math.max(2, xOf(e.end_s) - xOf(e.start_s))} y={p.top} height={p.h} class="effort" />
          {/each}
        {/if}
        {#each yTicks(p) as t (t.v)}
          <line x1={PAD_L} x2={W - PAD_R} y1={yOf(p, t.v)} y2={yOf(p, t.v)} class="grid" />
          <text x={PAD_L - 6} y={yOf(p, t.v) + 4} class="tick" text-anchor="end">{t.label}</text>
        {/each}
        {#if !p.tall}<line x1={PAD_L} x2={W - PAD_R} y1={p.top + p.h} y2={p.top + p.h} class="grid" />{/if}
        {#each p.asked as x (x.id)}
          {#if x.target.value == null}
            {@const hi = yOf(p, x.target.high ?? p.range[1])}
            {@const lo = yOf(p, x.target.low || p.range[0])}
            <rect x={xOf(x.start_s)} width={xOf(x.end_s) - xOf(x.start_s)} y={hi} height={lo - hi} class="band" />
            {#each [x.target.high, x.target.low].filter(Boolean) as edge (edge)}
              <line x1={xOf(x.start_s)} x2={xOf(x.end_s)} y1={yOf(p, edge)} y2={yOf(p, edge)} class="asked" />
            {/each}
          {/if}
        {/each}
        <text x={PAD_L} y={p.top - 8} class="name">{p.label}<tspan class="target" dx="6">{askedText(p) ? `target ${askedText(p)}` : p.unit}</tspan></text>
        {#if hover != null}<text x={W - PAD_R} y={p.top - 8} class="read" text-anchor="end">{fmt(p, p.points[hover])}</text>{/if}
        {#if p.area}<path d={pathFor(p, true)} class="area" style="fill:{p.color}" />{/if}
        <path d={pathFor(p)} class="line" class:thin={!p.tall} style="stroke:{p.color}" />
        {#each p.asked as x (x.id)}
          {#if x.target.value != null}
            <line x1={xOf(x.start_s)} x2={xOf(x.end_s)} y1={yOf(p, x.target.value)} y2={yOf(p, x.target.value)} class="asked" />
          {/if}
        {/each}
        {#if hover != null && p.points[hover] != null}
          <circle cx={xAt(hover)} cy={yOf(p, p.points[hover])} r="3.5" style="fill:{p.color}" class="dot" />
        {/if}
      {/each}
      {#if hover != null}
        <line x1={xAt(hover)} x2={xAt(hover)} y1={panels[0].top - 4} y2={foot} class="cross" />
        <text x={Math.min(Math.max(xAt(hover), PAD_L + 44), W - PAD_R - 44)} y={foot + 15} class="tick now" text-anchor="middle">{moment}</text>
      {:else}
        {#each xTicks as t (t)}
          <text x={xOf(t)} y={foot + 15} class="tick" text-anchor={t ? "middle" : "start"}>{t ? hms(t) : "0"}</text>
        {/each}
      {/if}
    </svg>
  {/if}
</div>

<style>
  /* A vertical swipe scrolls the page; a horizontal one moves the crosshair. */
  .chart { width: 100%; min-width: 0; touch-action: pan-y; }
  svg { display: block; width: 100%; height: auto; }
  .grid { stroke: var(--divider); stroke-width: 1; }
  .effort { fill: var(--surface-2); }
  .mark { font: 600 var(--fs-caption) var(--font-ui); fill: var(--ink-2); }
  .line { fill: none; stroke-width: 1.6; stroke-linejoin: round; }
  .line.thin { stroke-width: 1.2; }
  .area { opacity: 0.1; stroke: none; }
  .band { fill: var(--ink-2); opacity: 0.12; }
  .asked { stroke: var(--ink-0); stroke-width: 1.5; stroke-dasharray: 5 3; }
  .tick { font: 500 var(--fs-caption) var(--font-ui); font-variant-numeric: tabular-nums; fill: var(--ink-2); }
  .now { font-weight: 600; fill: var(--ink-0); }
  .name { font: 600 var(--fs-meta) var(--font-ui); fill: var(--ink-0); }
  .target { font-weight: 500; fill: var(--ink-2); }
  .read { font: 600 var(--fs-meta) var(--font-ui); font-variant-numeric: tabular-nums; fill: var(--ink-0); }
  .cross { stroke: var(--ink-2); stroke-width: 1; }
  .dot { stroke: var(--surface); stroke-width: 1.5; }
</style>
