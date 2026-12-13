<script>
  // Months by year: a row per calendar year, this year at the top, January to December across, each
  // month shaded by its total in the card's sport and measure on Consistency's ramp (not the
  // accent, which marks the one highlight: this month, so far, outlined). A month not yet begun is
  // empty; a month with nothing is the panel's grey. A month whose load is mostly on a flat per-hour
  // rate (load_basis duration, every swim) is striped, as Year by year stripes it. A tap or a hover reads the
  // month.
  import Frame from "./Frame.svelte";
  import Hatch from "./Hatch.svelte";
  import Tip from "./Tip.svelte";
  import { rampShade } from "../../stats/scale.js";
  import { total } from "../../units.js";
  import { MON } from "../../dates.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);
  const uid = $props.id();

  const GAP = 2;
  const PAD = { l: 34, r: 0, t: 16, b: 0 };
  const rows = $derived([...(data.rows ?? [])].reverse());
  const top = $derived(Math.max(0, ...rows.flatMap((row) => row.months.filter((v) => v != null))));
  const nowYear = $derived(Number(String(data.today).slice(0, 4)));
  const nowMonth = $derived(Number(String(data.today).slice(5, 7)) - 1);
  const cellW = $derived(Math.max(1, (w - PAD.l - PAD.r - 11 * GAP) / 12));
  const cellH = $derived(Math.max(1, Math.min(32, (h - PAD.t - PAD.b - (rows.length - 1) * GAP) / Math.max(1, rows.length))));
  const cx = (m) => PAD.l + m * (cellW + GAP);
  const cy = (r) => PAD.t + r * (cellH + GAP);
  // A month's name where the cells have room for three letters, else its initial.
  const monthName = (m) => (cellW >= 24 ? MON[m] : MON[m][0]);
  const mostlyEstimated = (row, m) => (row.estimated?.[m] ?? 0) > 0 && row.estimated[m] >= 0.5 * row.months[m];
  const shade = (value) => (value > 0 ? rampShade(value / (top || 1)) : "var(--surface-2)");

  const legend = $derived([
    { label: "More", swatch: "ramp" },
    ...(rows.some((row) => row.months.some((_v, m) => mostlyEstimated(row, m)))
      ? [{ label: "Mostly estimated", swatch: "hatch", tone: rampShade(0.5) }] : []),
    { label: "This month", swatch: "outline", tone: "var(--accent)" },
  ]);

  function show(event, row, m) {
    const value = row.months[m];
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    const now = row.year === nowYear && m === nowMonth;
    tip = {
      x: event.clientX - box.left, y: event.clientY - box.top,
      title: `${MON[m]} ${row.year}${now ? " · so far" : ""}`,
      rows: [
        ["Done", total(value, data.unit)],
        ...((row.estimated?.[m] ?? 0) > 0 ? [["Estimated", total(row.estimated[m], data.unit)]] : []),
      ],
    };
  }
</script>

<Frame bind:w bind:h {legend}>
  <svg width={w} height={h} role="img" aria-label="Totals by month, one row per year, in {data.unit}">
    <defs>
      <Hatch id="est-{uid}" />
    </defs>
    {#each MON as _name, m}
      <text x={cx(m) + cellW / 2} y="11" class="xtick" text-anchor="middle">{monthName(m)}</text>
    {/each}
    {#each rows as row, r}
      <text x={PAD.l - 6} y={cy(r) + cellH / 2 + 4} class="ytick" class:strong={row.year === nowYear}>{row.year}</text>
      {#each row.months as value, m}
        {#if value != null}
          {@const now = row.year === nowYear && m === nowMonth}
          <rect x={cx(m)} y={cy(r)} width={cellW} height={cellH} rx="2" style:fill={shade(value)} />
          {#if mostlyEstimated(row, m)}
            <rect x={cx(m)} y={cy(r)} width={cellW} height={cellH} rx="2" fill="url(#est-{uid})" />
          {/if}
          {#if now}
            <rect x={cx(m) + 1} y={cy(r) + 1} width={Math.max(0, cellW - 2)} height={Math.max(0, cellH - 2)} rx="1.5" class="now" />
          {/if}
          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <rect x={cx(m) - GAP / 2} y={cy(r) - GAP / 2} width={cellW + GAP} height={cellH + GAP} class="hit"
                onpointerenter={(e) => show(e, row, m)} onpointerdown={(e) => show(e, row, m)}
                onpointerleave={leave(() => (tip = null))} onpointercancel={() => (tip = null)} />
        {/if}
      {/each}
    {/each}
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  /* This month, so far: the grid's one highlight. */
  .now { fill: none; stroke: var(--accent); stroke-width: 2; }
</style>
