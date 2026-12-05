<script>
  // CTL, ATL and TSB. Two panels on one date axis: CTL and ATL above, TSB below, never a second
  // y-axis. The history is solid, with a bar of TSB for each day. The planned part is the forecast's
  // own days, from today to the last drafted Sunday: dashed lines, TSB's among them, and nothing past
  // them. CTL, the longer average, is blue and ATL, the last days' load, red; each past day's TSB bar
  // takes its band's colour on the scale between them (blue below the longer average, red above: the
  // server names the band, stats/form.js its colour), darker the further out, so the usual build sits
  // in the light steps and only the far ones are loud. The key under the plot sets the bands on the
  // number line with the server's edges and says which end is which, and the tooltip names the day's
  // band, so a colour is never the only word for it. A drafted day carries no band: its TSB is a
  // dashed line like the CTL and ATL above it. Today's CTL is the chart's one highlight.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, monthTicks, niceDomain, segments, ticks, time } from "../../stats/scale.js";
  import { monthItems, thinLabels } from "../../stats/layout.js";
  import { dayNumber, fmtDate } from "../../dates.js";
  import { signed } from "../../units.js";
  import { leave } from "../../stats/pointer.js";
  import { bandTone } from "../../stats/form.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 30, r: 8, t: 6, b: 20 };
  const GAP = 20;

  const history = $derived(data.history ?? []);
  const projection = $derived(data.projection ?? []);
  const nowPoint = $derived([...history].reverse().find((p) => p.ctl != null) ?? null);

  const x = $derived(time([data.start, data.end], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const topH = $derived(Math.max(60, (h - PAD.t - PAD.b - GAP) * 0.62));
  const botTop = $derived(PAD.t + topH + GAP);
  const botH = $derived(Math.max(30, h - PAD.b - botTop));

  const loadDomain = $derived.by(() => {
    const vals = [...history, ...projection].flatMap((p) => [p.ctl, p.atl]).filter((v) => v != null);
    return niceDomain(0, vals.length ? Math.max(...vals) : 10, { count: 3, zero: true });
  });
  const yLoad = $derived(linear(loadDomain, [PAD.t + topH, PAD.t]));
  const tsbDomain = $derived.by(() => {
    const vals = [...history, ...projection].map((p) => p.tsb).filter((v) => v != null);
    return niceDomain(vals.length ? Math.min(...vals) : -5, vals.length ? Math.max(...vals) : 5, { count: 2, zero: true });
  });
  const yTsb = $derived(linear(tsbDomain, [botTop + botH, botTop]));

  const line = (points, key) => segments(points.map((p) => ({ x: x(p.date), y: p[key] == null ? null : yLoad(p[key]) })));
  const ctlPath = $derived(line(history, "ctl"));
  const atlPath = $derived(line(history, "atl"));
  const ctlPlanned = $derived(line(projection, "ctl"));
  const atlPlanned = $derived(line(projection, "atl"));
  const tsbPlanned = $derived(segments(projection.map((p) => ({ x: x(p.date), y: p.tsb == null ? null : yTsb(p.tsb) }))));
  /** The bands left to right on the number line, lowest TSB first: the server sends them top down. */
  const strip = $derived([...(data.bands ?? [])].reverse());
  const area = $derived.by(() => {
    const pts = history.filter((p) => p.ctl != null);
    if (pts.length < 2) return "";
    const base = yLoad(loadDomain[0]).toFixed(1);
    return `M${x(pts[0].date).toFixed(1)},${base}` +
      pts.map((p) => `L${x(p.date).toFixed(1)},${yLoad(p.ctl).toFixed(1)}`).join("") +
      `L${x(pts[pts.length - 1].date).toFixed(1)},${base}Z`;
  });
  // The model's own definition, as written, with its first letter set as a sentence's: the plot's
  // description for a screen reader. The card's note keeps CTL's label in view.
  const definition = $derived.by(() => {
    const text = (data.labels?.ctl ?? "CTL describes recent training, not fitness").trim();
    return text[0].toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".");
  });

  /** Each band's words, by its key, for the tooltip. */
  const words = $derived(Object.fromEntries((data.bands ?? []).map((b) => [b.key, b.words])));

  const dayW = $derived(Math.max(1, x.days(1) - 0.6));
  const loadTicks = $derived(ticks(loadDomain[0], loadDomain[1], 3));
  const tsbTicks = $derived([...new Set([tsbDomain[1], 0, tsbDomain[0]])]);
  const months = $derived(thinLabels(monthItems(monthTicks(data.start, data.end, x, 34), x), { left: PAD.l, right: w }));
  const todayX = $derived(x(data.today));
  // "Today" beside its line, on the side with room.
  const todaySide = $derived(todayX + 44 > w ? "end" : "start");

  function bar(p) {
    return { x: x(p.date) - dayW / 2, y: Math.min(yTsb(0), yTsb(p.tsb)), height: Math.max(0.5, Math.abs(yTsb(p.tsb) - yTsb(0))) };
  }

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const day = x.invert(event.clientX - box.left + PAD.l);
    const pool = day > data.today ? projection : history;
    let best = null;
    for (const p of pool) {
      if (best == null || Math.abs(dayNumber(p.date) - dayNumber(day)) < Math.abs(dayNumber(best.date) - dayNumber(day))) best = p;
    }
    if (!best) { tip = null; return; }
    tip = {
      x: x(best.date), y: yLoad(best.ctl ?? loadDomain[0]),
      title: `${fmtDate(best.date)}${best.date > data.today ? " · drafted" : ""}`,
      rows: [["CTL", best.ctl?.toFixed(1) ?? "—"], ["ATL", best.atl?.toFixed(1) ?? "—"],
             ["TSB", [signed(best.tsb, 1), words[best.band]].filter(Boolean).join(" · ")]],
    };
  }
</script>

<Frame bind:w bind:h legend={[
  { label: "CTL", swatch: "line", tone: "var(--load-ctl)" },
  { label: "ATL", swatch: "thin", tone: "var(--load-atl)" },
]}>
  <svg width={w} height={h} role="img" aria-label="CTL and ATL above, TSB below, by date">
    <desc>{definition}</desc>
    {#each loadTicks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={yLoad(t)} y2={yLoad(t)} class="grid" />
      <text x={PAD.l - 6} y={yLoad(t) + 4} class="ytick">{t}</text>
    {/each}

    {#if area}<path d={area} class="area" />{/if}
    <path d={atlPath.d} class="atl" />
    {#each atlPath.isolated as p}<circle cx={p.x} cy={p.y} r="2.5" class="dot-atl" />{/each}
    <path d={ctlPath.d} class="ctl" />
    {#each ctlPath.isolated as p}<circle cx={p.x} cy={p.y} r="3" class="dot-ctl" />{/each}
    <path d={atlPlanned.d} class="atl planned" />
    <path d={ctlPlanned.d} class="ctl planned" />

    {#if nowPoint}
      <circle cx={x(nowPoint.date)} cy={yLoad(nowPoint.ctl)} r="4.5" class="end-dot" />
    {/if}
    <line x1={todayX} x2={todayX} y1={PAD.t} y2={botTop + botH} class="today" />
    <text x={todaySide === "start" ? todayX + 4 : todayX - 4} y={botTop - 6} class="xtick strong" text-anchor={todaySide}>Today</text>

    <line x1={PAD.l} x2={w - PAD.r} y1={yTsb(0)} y2={yTsb(0)} class="base" />
    {#each tsbTicks as t}
      {#if t !== 0}<line x1={PAD.l} x2={w - PAD.r} y1={yTsb(t)} y2={yTsb(t)} class="grid" />{/if}
      <text x={PAD.l - 6} y={yTsb(t) + 4} class="ytick">{signed(t)}</text>
    {/each}
    {#each history as p}
      {#if p.tsb != null}
        {@const b = bar(p)}
        <rect x={b.x} width={dayW} y={b.y} height={b.height} class="tsb" style:fill={bandTone(p.band)} />
      {/if}
    {/each}
    <!-- The planned part opens on today, at the top of today's bar. -->
    <path d={tsbPlanned.d} class="tsb-planned" />

    {#each months as m}
      <text x={m.x} y={h - 4} class="xtick tnum" text-anchor={m.anchor}>{m.text}</text>
    {/each}

    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, botTop + botH - PAD.t)}
          class="hit" onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
  {#snippet key()}
    {#if strip.length}
      <!-- The TSB bands as one strip on the number line, its ticks the edges between them, its ends
           saying what red and blue mean; a screen reader hears each band's range and words instead. -->
      <div class="bandkey">
        <span class="lead" aria-hidden="true">TSB</span>
        <div class="scale" aria-hidden="true">
          <div class="strip">
            {#each strip as band (band.key)}<span style:background={bandTone(band.key)}></span>{/each}
          </div>
          <div class="ticks">
            {#each data.edges ?? [] as edge, i (edge)}
              <span class="tnum" style:left="{(100 * (i + 1)) / strip.length}%">{signed(edge)}</span>
            {/each}
          </div>
          <div class="ends"><span>Load above average</span><span>Load below average</span></div>
        </div>
        <ul class="sr" aria-label="TSB bars, by the last days' load against the longer average">
          {#each data.bands as band (band.key)}<li>{`${band.range}: ${band.words}`}</li>{/each}
        </ul>
      </div>
    {/if}
  {/snippet}
</Frame>

<style>
  .area { fill: color-mix(in srgb, var(--load-ctl) 7%, transparent); }
  .ctl { fill: none; stroke: var(--load-ctl); stroke-width: 2.2; stroke-linejoin: round; }
  .atl { fill: none; stroke: var(--load-atl); stroke-width: 1.2; stroke-linejoin: round; }
  /* History is solid for every series; only the planned part is dashed. */
  .ctl.planned { stroke-dasharray: 5 4; stroke-width: 1.8; }
  .atl.planned { stroke-dasharray: 3 3; }
  .dot-ctl { fill: var(--load-ctl); }
  .dot-atl { fill: var(--load-atl); }
  .today { stroke: var(--ink-3); stroke-width: 1; stroke-dasharray: 2 3; }
  /* A past day's bar in its band's colour (set on the bar); a drafted day's TSB is dashed, as above. */
  .tsb { fill: var(--ink-3); }
  .tsb-planned { fill: none; stroke: var(--ink-2); stroke-width: 1.4; stroke-dasharray: 3 3; stroke-linejoin: round; }
  .bandkey { display: flex; align-items: flex-start; gap: var(--space-3); padding-left: var(--space-1);
             font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .bandkey .lead { font-weight: 600; color: var(--ink-0); }
  .scale { flex: 1; min-width: 0; }
  .strip { display: flex; gap: 1px; height: 8px; margin-top: 3px; }
  .strip span { flex: 1; }
  .strip span:first-child { border-radius: 2px 0 0 2px; }
  .strip span:last-child { border-radius: 0 2px 2px 0; }
  .ticks { position: relative; height: 1.3em; margin-top: 2px; }
  .ticks span { position: absolute; top: 0; transform: translateX(-50%); }
  .ends { display: flex; justify-content: space-between; gap: var(--space-3); color: var(--ink-1); }
  .hit { cursor: crosshair; }
</style>
