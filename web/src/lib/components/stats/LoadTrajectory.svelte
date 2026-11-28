<script>
  // CTL, ATL and TSB. Two panels on one date axis: CTL and ATL above, TSB below, never a second
  // y-axis. The history is solid, with a bar of TSB for each day. The planned part is the forecast's
  // own days, from today to the last drafted Sunday: dashed lines and a lighter bar for each day, and
  // nothing past them. Every line is ink or grey; today's CTL is the chart's one highlight.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, monthTicks, niceDomain, segments, ticks, time } from "../../stats/scale.js";
  import { monthItems, thinLabels } from "../../stats/layout.js";
  import { dayNumber, fmtDate } from "../../dates.js";
  import { signed } from "../../units.js";
  import { leave } from "../../stats/pointer.js";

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
      rows: [["CTL", best.ctl?.toFixed(1) ?? "—"], ["ATL", best.atl?.toFixed(1) ?? "—"], ["TSB", signed(best.tsb, 1)]],
    };
  }
</script>

<Frame bind:w bind:h legend={[
  { label: "CTL", swatch: "line", tone: "var(--ink-0)" },
  { label: "ATL", swatch: "thin", tone: "var(--chart-2)" },
  { label: "TSB", swatch: "box", tone: "var(--ink-3)" },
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
        <rect x={b.x} width={dayW} y={b.y} height={b.height} class="tsb" />
      {/if}
    {/each}
    <!-- The planned part opens on today, which the history has already drawn. -->
    {#each projection.slice(1) as p}
      {#if p.tsb != null}
        {@const b = bar(p)}
        <rect x={b.x} width={dayW} y={b.y} height={b.height} class="tsb planned" />
      {/if}
    {/each}

    {#each months as m}
      <text x={m.x} y={h - 4} class="xtick tnum" text-anchor={m.anchor}>{m.text}</text>
    {/each}

    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, botTop + botH - PAD.t)}
          class="hit" onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .area { fill: var(--contour); }
  .ctl { fill: none; stroke: var(--ink-0); stroke-width: 2.2; stroke-linejoin: round; }
  .atl { fill: none; stroke: var(--chart-2); stroke-width: 1.2; stroke-linejoin: round; }
  /* History is solid for every series; only the planned part is dashed. */
  .ctl.planned { stroke-dasharray: 5 4; stroke-width: 1.8; stroke: var(--ink-1); }
  .atl.planned { stroke-dasharray: 3 3; }
  .dot-ctl { fill: var(--ink-0); }
  .dot-atl { fill: var(--chart-2); }
  .today { stroke: var(--ink-3); stroke-width: 1; stroke-dasharray: 2 3; }
  /* A bar for each day: the done part darker, the planned part lighter, both a mark a reader can see. */
  .tsb { fill: var(--ink-3); }
  .tsb.planned { fill: var(--pending-bar); }
  .hit { cursor: crosshair; }
</style>
