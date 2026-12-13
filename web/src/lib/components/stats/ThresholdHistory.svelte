<script>
  // One threshold's step line: what the selection pipeline selected, replayed where its evidence
  // changed. A value holds until the next step, and a step with no usable value breaks the line. Watts
  // read upward; a speed reads as a pace, faster up, per km for a run and per 100 m for a swim. Status is
  // told by shape: an authoritative value is a solid line with a filled dot where it starts, a provisional
  // one is dashed with a hollow dot. Today's value is the chart's one highlight.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, monthTicks, niceDomain, ticks, time } from "../../stats/scale.js";
  import { monthItems, paceTicks, thinLabels, thresholdPieces } from "../../stats/layout.js";
  import { fmtDate } from "../../dates.js";
  import { bare, measure } from "../../units.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 36, r: 8, t: 22, b: 20 };
  const UNIT = { bike: "W", run: "/km", swim: "/100 m" };
  // Where a value came from, in the athlete's words ("session", never "workout").
  const SOURCE = {
    protocol_test: "Test", lab_test: "Lab test", race_derived: "Race", manual_entry: "Entry",
    vendor_estimate: "Device estimate", workout_derived: "Session", submax_model: "Estimate",
  };
  const STATUS = { authoritative: "Confirmed", provisional: "Provisional" };

  const steps = $derived(data.steps ?? []);
  const pieces = $derived(thresholdPieces(steps, data.end));
  const x = $derived(time([data.start, data.end], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const scale = $derived.by(() => {
    const vals = pieces.map((p) => p.value);
    if (!vals.length) return { domain: [0, 1], ticks: [] };
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const pad = Math.max((hi - lo) * 0.25, hi * 0.03);
    if (data.unit === "W") {
      const domain = niceDomain(lo - pad, hi + pad, { count: 3 });
      return { domain, ticks: ticks(domain[0], domain[1], 3) };
    }
    const domain = [lo - pad, hi + pad];
    return { domain, ticks: paceTicks(domain[0], domain[1], 3, data.sport === "swim" ? 100 : 1000) };
  });
  const y = $derived(linear(scale.domain, [h - PAD.b, PAD.t]));
  const months = $derived(thinLabels(monthItems(monthTicks(data.start, data.end, x, 34), x), { left: PAD.l, right: w }));
  const last = $derived(steps.at(-1)?.value != null ? steps.at(-1) : null);
  const says = (value) => measure(value, data.unit, data.sport);

  const legend = $derived.by(() => {
    const seen = new Set(pieces.map((p) => p.status));
    if (seen.size < 2) return [];
    return [
      { label: STATUS.authoritative, swatch: "line", tone: "var(--chart-line)" },
      { label: STATUS.provisional, swatch: "dash", tone: "var(--ink-1)" },
    ];
  });

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const day = x.invert(event.clientX - box.left + PAD.l);
    const step = [...steps].reverse().find((s) => s.date <= day) ?? steps[0];
    if (!step) { tip = null; return; }
    tip = {
      x: event.clientX - box.left + PAD.l, y: step.value != null ? y(step.value) : PAD.t,
      title: fmtDate(step.date),
      rows: step.value != null
        ? [[STATUS[step.status] ?? "Selected", says(step.value)],
           ...(step.source_type ? [[SOURCE[step.source_type] ?? "Entry", fmtDate(step.source_date ?? step.date)]] : [])]
        : [["None in use", ""]],
    };
  }
</script>

<Frame bind:w bind:h {legend}>
  <svg width={w} height={h} role="img" aria-label="Threshold by date, in {UNIT[data.sport]}">
    <text x="0" y="11" class="unit">{UNIT[data.sport]}</text>
    {#each scale.ticks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{bare(says(t))}</text>
    {/each}
    {#each pieces as p}
      <line x1={x(p.from)} x2={x(p.to)} y1={y(p.value)} y2={y(p.value)} class="step {p.status}" />
      {#if p.riseTo != null}
        <line x1={x(p.to)} x2={x(p.to)} y1={y(p.value)} y2={y(p.riseTo)} class="riser" />
      {/if}
      <circle cx={x(p.from)} cy={y(p.value)} r="3.5" class="start {p.status}" />
    {/each}
    {#if last}<circle cx={x(data.end)} cy={y(last.value)} r="4.5" class="end-dot" />{/if}
    {#each months as m}
      <text x={m.x} y={h - 4} class="xtick" text-anchor={m.anchor}>{m.text}</text>
    {/each}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, h - PAD.t - PAD.b)} class="hit"
          onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .step { stroke: var(--chart-line); stroke-width: 2.5; stroke-linecap: round; }
  .step.provisional { stroke: var(--ink-1); stroke-width: 2; stroke-dasharray: 5 4; stroke-linecap: butt; }
  .riser { stroke: var(--ink-3); stroke-width: 1; }
  .start { fill: var(--chart-line); stroke: var(--surface); stroke-width: 1.5; }
  .start.provisional { fill: var(--surface); stroke: var(--ink-1); stroke-width: 1.6; }
  .hit { cursor: crosshair; }
</style>
