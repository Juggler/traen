<script>
  // A week's done and planned on one axis, shared by weekly load, weekly hours, plan completion and
  // long sessions: done solid, the planned outline behind it, numbers only where they exist (the
  // payload's horizon rule). The current week is the chart's one highlight, and the dashed line marks
  // today inside it.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { barPath, linear, slots } from "../../stats/scale.js";
  import { dayWithinWeek, thinLabels, weekAxis, weekMonthItems } from "../../stats/layout.js";
  import { shortDate, weekLabel } from "../../dates.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 34, r: 2, t: 22, b: 20 };
  const weeks = $derived(data.weeks ?? []);
  const axis = $derived(weekAxis(data.unit, Math.max(0, ...weeks.flatMap((wk) => [wk.done ?? 0, wk.planned ?? 0]))));
  const yBase = $derived(h - PAD.b);
  const y = $derived(linear(axis.domain, [yBase, PAD.t]));
  const s = $derived(slots(weeks.length, [PAD.l, Math.max(PAD.l + 10, w - PAD.r)], 2, 24));
  const inset = $derived(Math.max(1.5, s.width * 0.12));

  const nowIndex = $derived(weeks.findIndex((wk) => wk.state === "current"));
  const todayX = $derived(nowIndex >= 0 ? s.x(nowIndex) + s.width * dayWithinWeek(data.today, weeks[nowIndex].start) : null);
  const labels = $derived(thinLabels([
    ...(todayX != null ? [{ x: todayX, text: "Today", today: true }] : []),
    ...weekMonthItems(weeks.map((wk) => wk.start), s.center),
  ], { left: PAD.l, right: w }));

  const legend = $derived([
    ...(weeks.some((wk) => wk.state === "past" && wk.done > 0) ? [{ label: "Done", swatch: "box", tone: "var(--pending-bar)" }] : []),
    ...(weeks.some((wk) => wk.planned > 0) ? [{ label: "Planned", swatch: "outline" }] : []),
    ...(weeks.some((wk) => wk.state === "current" && wk.done > 0) ? [{ label: "This week", swatch: "box", tone: "var(--accent)" }] : []),
  ]);

  const SUFFIX = { current: " · so far", drafted: " · drafted" };
  function show(event, wk) {
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    tip = {
      x: event.clientX - box.left, y: event.clientY - box.top,
      title: `${weekLabel(wk.iso_week)} · ${shortDate(wk.start)}${SUFFIX[wk.state] ?? ""}`,
      rows: [
        ...(wk.done != null ? [["Done", axis.value(wk.done)]] : []),
        ...(wk.planned != null ? [["Planned", axis.value(wk.planned)]] : []),
      ],
    };
  }
</script>

<Frame bind:w bind:h {legend}>
  <svg width={w} height={h} role="img" aria-label="Done and planned by week, in {data.unit}">
    <text x="0" y="11" class="unit">{axis.name}</text>
    {#each axis.ticks as t}
      {#if t > 0}<line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />{/if}
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{axis.tick(t)}</text>
    {/each}
    {#if todayX != null}<line x1={todayX} x2={todayX} y1={PAD.t - 6} y2={yBase} class="today" />{/if}
    {#each weeks as wk, i}
      {@const x0 = s.x(i)}
      {@const planned = wk.planned > 0}
      {#if planned}
        <rect x={x0 + 0.6} y={y(wk.planned)} width={Math.max(0.5, s.width - 1.2)} height={yBase - y(wk.planned)} rx="1.5"
              class="planned" class:now={wk.state === "current" && !(wk.done > 0)} />
      {/if}
      {#if wk.done > 0}
        <path d={barPath(x0 + (planned ? inset : 0), Math.max(1, s.width - (planned ? 2 * inset : 0)), yBase, y(wk.done), 2)}
              class="done" class:now={wk.state === "current"} />
      {/if}
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <rect x={PAD.l + i * s.step} y={PAD.t} width={s.step} height={Math.max(0, yBase - PAD.t)} class="hit"
            onpointerenter={(e) => show(e, wk)} onpointerdown={(e) => show(e, wk)}
            onpointerleave={leave(() => (tip = null))} onpointercancel={() => (tip = null)} />
    {/each}
    <line x1={PAD.l} x2={w - PAD.r} y1={yBase} y2={yBase} class="base" />
    {#each labels as label}
      <text x={label.x} y={h - 4} class="xtick" class:strong={label.today} text-anchor={label.anchor}>{label.text}</text>
    {/each}
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .done { fill: var(--pending-bar); }
  /* The current week: the chart's one highlight. */
  .done.now { fill: var(--accent); }
  .planned { fill: none; stroke: var(--ink-1); stroke-width: 1.2; }
  .planned.now { stroke: var(--accent); stroke-width: 1.5; }
  .today { stroke: var(--ink-1); stroke-width: 1.2; stroke-dasharray: 3 3; }
</style>
