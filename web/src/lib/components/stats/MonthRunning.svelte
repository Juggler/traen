<script>
  // Coach cost: one month's running total, day by day, from nothing at the start of its first day
  // (traen/app/coach_cost.py; days in UTC, as the cap counts them). The line climbs on each day with
  // spend and runs flat between. The month still running stops at today, with a today line, and its
  // total there is the chart's one highlight; an ended month runs to its last day, where the highlight is.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, niceDomain, segments, ticks } from "../../stats/scale.js";
  import { plain, thinLabels } from "../../stats/layout.js";
  import { leave } from "../../stats/pointer.js";
  import { addDays, fmtDate, shortDate } from "../../dates.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const values = $derived(data.values ?? []);
  const days = $derived(values.length);
  // Day d's total stands at x = d, the end of that day; x = 0 is the month's start, at nothing.
  const end = $derived(values.findLastIndex((v) => v != null) + 1);
  const money = (v) => `$${v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const tickText = (t) => (Number.isInteger(t) ? `$${plain(t)}` : money(t));

  const domain = $derived(niceDomain(0, Math.max(1, ...values.filter((v) => v != null)), { count: 3, zero: true }));
  const yTicks = $derived(ticks(domain[0], domain[1], 3));
  const PAD = $derived({ l: Math.max(34, 8 + Math.max(...yTicks.map((t) => tickText(t).length)) * 6.4), r: 12, t: 22, b: 20 });
  const x = $derived(linear([0, Math.max(1, days)], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const y = $derived(linear(domain, [h - PAD.b, PAD.t]));
  const path = $derived(segments([{ x: x(0), y: y(0) }, ...values.map((v, i) => ({ x: x(i + 1), y: v == null ? null : y(v) }))]));
  const todayDay = $derived(data.today ? Number(data.today.slice(8, 10)) : null);
  // Today first, so it keeps its place; then the month's first day by name and each week's first after it.
  const labels = $derived(thinLabels([
    ...(todayDay ? [{ x: x(todayDay), text: "Today", today: true }] : []),
    { x: x(1), text: shortDate(data.month) },
    ...[8, 15, 22, 29].filter((d) => d <= days).map((d) => ({ x: x(d), text: String(d) })),
  ], { left: PAD.l, right: w }));

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const day = Math.max(1, Math.min(end, Math.round(x.invert(event.clientX - box.left + PAD.l))));
    const total = values[day - 1];
    if (total == null) { tip = null; return; }
    tip = {
      x: x(day), y: y(total), title: fmtDate(addDays(data.month, day - 1)),
      rows: [["Spent", money(total - (day > 1 ? values[day - 2] : 0))], ["Month to date", money(total)]],
    };
  }
</script>

<Frame bind:w bind:h>
  <svg width={w} height={h} role="img" aria-label="Coach cost through the month, a running total in US dollars">
    {#each yTicks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{tickText(t)}</text>
    {/each}
    {#each labels as label}
      <text x={label.x} y={h - 4} class="xtick" class:strong={label.today} text-anchor={label.anchor}>{label.text}</text>
    {/each}
    {#if todayDay}<line x1={x(todayDay)} x2={x(todayDay)} y1={PAD.t} y2={h - PAD.b} class="today" />{/if}
    <path d={path.d} class="total" />
    {#if end > 0}<circle cx={x(end)} cy={y(values[end - 1])} r="4.5" class="end-dot" />{/if}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, h - PAD.t - PAD.b)}
          class="hit" onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .today { stroke: var(--ink-3); stroke-width: 1; stroke-dasharray: 2 3; }
  .total { fill: none; stroke: var(--chart-line); stroke-width: 2.5; stroke-linejoin: round; stroke-linecap: round; }
</style>
