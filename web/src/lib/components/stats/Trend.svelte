<script>
  // One measure over time, shared by efficiency, the endurance score and VO2max, HRV, resting heart
  // rate, sleep and weight. `sparse` says how to draw it (chart rule 8). False: `points` covers the
  // whole axis, and a None breaks the line. With an `average`, the points run thin and faint under it,
  // and the `baseline` is dashed; alone, they are the chart's bold line. True: `points` are the readings
  // alone, dots with no line between them. The newest reading is the chart's one highlight. A body card
  // carries the recorded illnesses (`illnesses`, D221): each a quiet band behind the readings, named
  // "Ill" in the key under the plot and in the readout of a night or week inside it, so the band is
  // never colour alone; a screen reader hears the spans in the key.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, monthTicks, segments, time } from "../../stats/scale.js";
  import { monthItems, thinLabels, trendAxis } from "../../stats/layout.js";
  import { addDays, dayNumber, fmtDate, shortDate, spanLabel } from "../../dates.js";
  import { hm } from "../../durations.js";
  import { reading } from "../../units.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 36, r: 8, t: 22, b: 20 };
  const points = $derived(data.points ?? []);
  const average = $derived(data.average ?? null);
  const baseline = $derived(data.baseline ?? null);
  const values = (series) => (series ?? []).map((p) => p.value);

  const axis = $derived(trendAxis([...values(points), ...values(average), ...values(baseline)], data.unit));
  const x = $derived(time([data.start, data.end], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const y = $derived(linear(axis.domain, [h - PAD.b, PAD.t]));
  const path = (series) => segments(series.map((p) => ({ x: x(p.date), y: p.value == null ? null : y(p.value) })));
  const pointsPath = $derived(data.sparse ? null : path(points));
  const averagePath = $derived(average ? path(average) : null);
  const baselinePath = $derived(baseline ? path(baseline) : null);
  const newest = (series) => (series ? [...series].reverse().find((p) => p.value != null) ?? null : null);
  // The bold series' newest reading: the highlight, and where the eye ends.
  const last = $derived(newest(average) ?? newest(points));
  const months = $derived(thinLabels(monthItems(monthTicks(data.start, data.end, x, 34), x), { left: PAD.l, right: w }));

  // Each band from half a day before its first night to half a day after its last, at least 3 px wide, so
  // a few days ill still show on a two-year axis (about half a pixel a day on a phone).
  const MIN_BAND_PX = 3;
  const bands = $derived((data.illnesses ?? []).map((b) => {
    const half = x.days(0.5);
    let x0 = Math.max(PAD.l, x(b.from) - half);
    let x1 = Math.min(w - PAD.r, x(b.to) + half);
    if (x1 - x0 < MIN_BAND_PX) {
      const mid = (x0 + x1) / 2;
      x0 = mid - MIN_BAND_PX / 2;
      x1 = mid + MIN_BAND_PX / 2;
    }
    return { ...b, x: x0, width: x1 - x0 };
  }));
  // The band a night falls in; a week's mean, the band any of its seven days falls in. A band's words
  // name its year where it is not the axis end's, today's (`spanLabel`): a year or two back reads so.
  const illOn = (date) => (data.illnesses ?? []).find((b) => b.first <= addDays(date, data.weekly ? 6 : 0) && b.last >= date);

  // A body card at a year or two draws each week's mean alone (stats/window.js): named, since at its
  // shorter ranges the same card draws each night under a 7-day line.
  const legend = $derived(average ? [
    { label: "Each night", swatch: "thin", tone: "var(--chart-2)" },
    { label: "7-day", swatch: "line", tone: "var(--chart-line)" },
    ...(baseline ? [{ label: "Baseline", swatch: "dash", tone: "var(--ink-2)" }] : []),
  ] : data.weeklyMeans ? [{ label: "Weekly mean", swatch: "line", tone: "var(--chart-line)" }] : []);

  const shown = (value) => {
    if (value == null) return "—";
    if (data.unit === "h") return hm(value * 60);
    return data.unit ? `${reading(value)} ${data.unit}` : reading(value);
  };
  const at = (series, date) => series?.find((p) => p.date === date)?.value ?? null;

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const day = dayNumber(x.invert(event.clientX - box.left + PAD.l));
    let best = null;
    for (const p of points) {
      if (p.value != null && (best == null || Math.abs(dayNumber(p.date) - day) < Math.abs(dayNumber(best.date) - day))) best = p;
    }
    if (!best) { tip = null; return; }
    const ill = illOn(best.date);
    tip = {
      x: x(best.date), y: y(best.value),
      title: data.weekly ? `Week of ${shortDate(best.date)}` : fmtDate(best.date),
      rows: [
        ...(average
          ? [["Night", shown(best.value)], ["7-day", shown(at(average, best.date))],
             ...(baseline ? [["Baseline", shown(at(baseline, best.date))]] : [])]
          : [[data.weekly ? "Mean" : "Reading", shown(best.value)]]),
        ...(ill ? [["Ill", spanLabel(ill.first, ill.last, data.end)]] : []),
      ],
    };
  }
</script>

<Frame bind:w bind:h {legend}>
  <svg width={w} height={h} role="img" aria-label="Readings by date{data.unit ? `, in ${data.unit}` : ''}">
    {#if data.unit}<text x="0" y="11" class="unit">{data.unit}</text>{/if}
    {#each bands as b (b.first)}
      <rect x={b.x} y={PAD.t} width={b.width} height={Math.max(0, h - PAD.t - PAD.b)} class="ill" data-ill={b.first} />
    {/each}
    {#each axis.ticks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{axis.tick(t)}</text>
    {/each}
    {#if data.sparse}
      {#each points as p}
        {#if p.value != null}<circle cx={x(p.date)} cy={y(p.value)} r={points.length > 60 ? 2.2 : 3} class="reading" />{/if}
      {/each}
    {:else}
      <path d={pointsPath.d} class={average ? "faint" : "bold"} />
      {#each pointsPath.isolated as p}<circle cx={p.x} cy={p.y} r={average ? 1.5 : 3} class={average ? "faint-dot" : "bold-dot"} />{/each}
    {/if}
    {#if baselinePath}<path d={baselinePath.d} class="baseline" />{/if}
    {#if averagePath}
      <path d={averagePath.d} class="bold" />
      {#each averagePath.isolated as p}<circle cx={p.x} cy={p.y} r="3" class="bold-dot" />{/each}
    {/if}
    {#if last}<circle cx={x(last.date)} cy={y(last.value)} r="4.5" class="end-dot" />{/if}
    {#each months as m}
      <text x={m.x} y={h - 4} class="xtick" text-anchor={m.anchor}>{m.text}</text>
    {/each}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, h - PAD.t - PAD.b)} class="hit"
          onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
  {#snippet key()}
    {#if bands.length}
      <p class="illkey"><span class="sw" aria-hidden="true"></span>Ill<span class="sr">{`: ${bands.map((b) => spanLabel(b.first, b.last, data.end)).join(", ")}`}</span></p>
    {/if}
  {/snippet}
</Frame>

<style>
  .faint { fill: none; stroke: var(--chart-2); stroke-width: 1; stroke-linejoin: round; }
  .faint-dot { fill: var(--chart-2); }
  .bold { fill: none; stroke: var(--chart-line); stroke-width: 2.2; stroke-linejoin: round; stroke-linecap: round; }
  .bold-dot { fill: var(--chart-line); }
  .baseline { fill: none; stroke: var(--ink-2); stroke-width: 1.4; stroke-dasharray: 5 4; }
  .reading { fill: var(--ink-1); }
  /* Behind every mark, never over one: the band only shades the days, as quiet as a well. */
  .ill { fill: var(--ill-band); }
  .illkey { display: flex; align-items: center; gap: 6px; margin: 0; padding-left: var(--space-1);
            font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-1); }
  /* The key's swatch is the band's tint inside a line, since the tint alone is under 3:1 on the card. */
  .sw { width: 12px; height: 10px; border-radius: 2px; background: var(--ill-band); box-shadow: inset 0 0 0 1px var(--border-2); }
  .hit { cursor: crosshair; }
</style>
