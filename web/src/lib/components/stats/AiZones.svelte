<script>
  // The AI agents' weekly estimates of five zones (D318), stacked as bands in the zone colours watches use, each
  // week a column at the middle of its estimates, held to the next. Z1 runs down and Z5 up to the plot's edges:
  // neither has an outer limit. The dashed line is the tested threshold, what the pipeline selected from a test or
  // a race, and it alone reaches back to before the first estimate. The bands are tints, so the line reads over
  // them, and each is named beside its newest column. Watts read upward and a pace faster up.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, monthTicks, ticks, time } from "../../stats/scale.js";
  import { monthItems, paceTicks, thinLabels, thresholdPieces } from "../../stats/layout.js";
  import { addDays, fmtDate, shortDate } from "../../dates.js";
  import { bare, measure } from "../../units.js";
  import { leave } from "../../stats/pointer.js";
  import { zoneTone } from "../../zones.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 36, r: 26, t: 22, b: 20 };
  const ZONES = ["Z1", "Z2", "Z3", "Z4", "Z5"];
  const TESTED = { bike: "Tested FTP", run: "Tested threshold pace" };
  const tint = (zone) => `color-mix(in srgb, ${zoneTone(zone)} 42%, var(--surface))`;

  const columns = $derived(data.columns ?? []);
  const over = $derived(addDays(data.end, 1));
  const tested = $derived(thresholdPieces(data.tested, over));
  const x = $derived(time([data.start, over], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  // Room outside the four limits for the two open zones, about a zone's own width each.
  const domain = $derived.by(() => {
    const limits = columns.flatMap((c) => c.limits);
    const vals = [...limits, ...tested.map((p) => p.value)];
    if (!vals.length) return [0, 1];
    const open = limits.length ? (Math.max(...limits) - Math.min(...limits)) / 4 : 0;
    const around = Math.max(open, Math.max(...vals) * 0.03);
    return [Math.min(...vals) - around, Math.max(...vals) + around];
  });
  const y = $derived(linear(domain, [h - PAD.b, PAD.t]));
  const yTicks = $derived(!columns.length && !tested.length ? [] : data.unit === "W" ? ticks(domain[0], domain[1], 4) : paceTicks(domain[0], domain[1], 4));
  const says = (value) => measure(value, data.unit, data.sport);
  const months = $derived(thinLabels(monthItems(monthTicks(data.start, data.end, x, 34), x), { left: PAD.l, right: w - PAD.r }));

  /** A column's zones as spans of the axis, Z1 first. */
  const zonesOf = (c) => ZONES.map((zone, i) => ({
    zone, foot: y(c.limits[i - 1] ?? domain[0]), top: y(c.limits[i] ?? domain[1]),
  }));
  const names = $derived(columns.length ? zonesOf(columns.at(-1)) : []);

  function reads(limits) {
    const [z1, z2, z3, z4] = limits.map(says);
    // The lower number first, so of two paces the faster.
    const [under, up, span] = data.unit === "W" ? ["under", "and up", (easy, hard) => `${bare(easy)} to ${hard}`]
      : ["slower than", "and faster", (easy, hard) => `${bare(hard)} to ${easy}`];
    return [["Z5", `${z4} ${up}`], ["Z4", span(z3, z4)], ["Z3", span(z2, z3)], ["Z2", span(z1, z2)], ["Z1", `${under} ${z1}`]];
  }

  function onMove(event) {
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    const px = event.clientX - box.left;
    const day = x.invert(px);
    const column = columns.find((c) => c.from <= day && day < c.to);
    const test = tested.findLast((p) => p.from <= day);
    const rows = [...(column ? reads(column.limits) : []), ...(test && day <= test.to ? [[TESTED[data.sport], says(test.value)]] : [])];
    tip = rows.length ? {
      x: px, y: event.clientY - box.top, title: column ? `AI estimate, week of ${shortDate(column.week)}` : fmtDate(day), rows,
    } : null;
  }
</script>

<Frame bind:w bind:h legend={tested.length ? [{ label: TESTED[data.sport], swatch: "dash", tone: "var(--ink-0)" }] : []}>
  <svg width={w} height={h} role="img" aria-label="AI-estimated zones by week{tested.length ? ', and the tested threshold' : ''}">
    <text x="0" y="11" class="unit">{data.unit === "W" ? "W" : "/km"}</text>
    {#each yTicks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{bare(says(t))}</text>
    {/each}
    {#each columns as column (column.week)}
      {#each zonesOf(column) as z (z.zone)}
        <!-- Half a pixel wider, so neighbouring weeks leave no seam between them. -->
        <rect x={x(column.from)} y={z.top} width={x(column.to) - x(column.from) + 0.5} height={Math.max(0, z.foot - z.top - 1)}
              fill={tint(z.zone)} data-zone={z.zone} />
      {/each}
    {/each}
    {#each ["halo", "tested"] as stroke}
      {#each tested as p}
        <line x1={x(p.from)} x2={x(p.to)} y1={y(p.value)} y2={y(p.value)} class={stroke} />
        {#if p.riseTo != null}<line x1={x(p.to)} x2={x(p.to)} y1={y(p.value)} y2={y(p.riseTo)} class={stroke} />{/if}
      {/each}
    {/each}
    {#each names as z (z.zone)}
      <text x={x(columns.at(-1).to) + 6} y={(z.foot + z.top) / 2 + 4} class="name">{z.zone}</text>
    {/each}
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
  .tested { stroke: var(--ink-0); stroke-width: 2; stroke-dasharray: 5 4; }
  /* The card's own white under the dashes, so the line reads on every band. */
  .halo { stroke: var(--surface); stroke-width: 4; opacity: 0.7; }
  .name { font: 700 var(--fs-caption) var(--font-ui); fill: var(--ink-1); }
  .hit { cursor: crosshair; }
</style>
