<script>
  // Year by year: a bar per calendar year, from the first with an activity to this one, in the card's
  // sport and measure. This year is so far: its bar is the chart's one highlight, and what its planned
  // weeks add after today stands on it as an outline, as Weekly volume outlines a week's plan. A load's
  // part on a flat per-hour rate (load_basis duration, every swim: measured by nothing) is striped above the
  // measured part, so a year of imported rows reads as estimated at a glance; the card's note names
  // those years. A tap or a hover reads the year.
  import Frame from "./Frame.svelte";
  import Hatch from "./Hatch.svelte";
  import Tip from "./Tip.svelte";
  import { barPath, linear, slots } from "../../stats/scale.js";
  import { thinLabels, totalAxis } from "../../stats/layout.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);
  const uid = $props.id();

  const CHAR_W = 6.4;
  const years = $derived(data.years ?? []);
  const axis = $derived(totalAxis(data.unit, Math.max(0, ...years.map((yr) => yr.done + (yr.planned ?? 0)))));
  // Room on the left for the widest tick: "30,000" needs more than "60".
  const PAD = $derived({ l: Math.max(30, 8 + Math.max(...axis.ticks.map((t) => axis.tick(t).length)) * CHAR_W), r: 2, t: 22, b: 20 });
  const yBase = $derived(h - PAD.b);
  const y = $derived(linear(axis.domain, [yBase, PAD.t]));
  const s = $derived(slots(years.length, [PAD.l, Math.max(PAD.l + 10, w - PAD.r)], 4, 56));
  const inset = $derived(Math.max(1.5, s.width * 0.12));
  const measured = (yr) => Math.max(0, yr.done - (yr.estimated ?? 0));

  // Each year named in full where the slots have room, else by its last two digits ("’19"); this year
  // first, then back from it, so a label that has to go is an old year's.
  const labels = $derived.by(() => {
    const short = s.step < 4 * CHAR_W + 6;
    return thinLabels(
      years.map((yr, i) => ({ x: s.center(i), text: short ? `’${String(yr.year).slice(2)}` : String(yr.year), today: yr.partial })).reverse(),
      { left: PAD.l, right: w, gap: 3 },
    );
  });

  const estimated = $derived(years.some((yr) => yr.estimated > 0));
  const legend = $derived([
    ...(years.some((yr) => !yr.partial && measured(yr) > 0)
      ? [{ label: estimated ? "Measured" : "Done", swatch: "box", tone: "var(--pending-bar)" }] : []),
    ...(estimated ? [{ label: "Estimated", swatch: "hatch", tone: "var(--pending-bar)" }] : []),
    ...(years.some((yr) => yr.planned > 0) ? [{ label: "Planned", swatch: "outline" }] : []),
    ...(years.some((yr) => yr.partial && measured(yr) > 0) ? [{ label: "This year", swatch: "box", tone: "var(--accent)" }] : []),
  ].slice(0, 3));

  function show(event, yr) {
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    tip = {
      x: event.clientX - box.left, y: event.clientY - box.top,
      title: `${yr.year}${yr.partial ? " · so far" : ""}`,
      rows: [
        ["Done", axis.value(yr.done)],
        ...(yr.estimated > 0 ? [["Estimated", axis.value(yr.estimated)]] : []),
        ...(yr.planned > 0 ? [["Planned", axis.value(yr.planned)]] : []),
      ],
    };
  }
</script>

<Frame bind:w bind:h {legend}>
  <svg width={w} height={h} role="img" aria-label="Totals by calendar year, in {data.unit}">
    <defs>
      <Hatch id="est-{uid}" />
    </defs>
    <text x="0" y="11" class="unit">{axis.name}</text>
    {#each axis.ticks as t}
      {#if t > 0}<line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />{/if}
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{axis.tick(t)}</text>
    {/each}
    {#each years as yr, i}
      {@const planned = yr.planned > 0}
      {@const x0 = s.x(i) + (planned ? inset : 0)}
      {@const width = Math.max(1, s.width - (planned ? 2 * inset : 0))}
      {@const solid = measured(yr)}
      {#if planned}
        <rect x={s.x(i) + 0.6} y={y(yr.done + yr.planned)} width={Math.max(0.5, s.width - 1.2)}
              height={yBase - y(yr.done + yr.planned)} rx="1.5" class="planned" />
      {/if}
      {#if solid > 0}
        <path d={barPath(x0, width, yBase, y(solid), yr.estimated > 0 ? 0 : 2)} class="done" class:now={yr.partial} />
      {/if}
      {#if yr.estimated > 0}
        {@const bottom = solid > 0 ? y(solid) - 1 : yBase}
        <!-- The estimated part, over the measured one with the card's 1px between them. -->
        <path d={barPath(x0, width, bottom, Math.min(y(yr.done), bottom - 0.5), 2)} class="estimated" />
        <path d={barPath(x0, width, bottom, Math.min(y(yr.done), bottom - 0.5), 2)} fill="url(#est-{uid})" />
      {/if}
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <rect x={PAD.l + i * s.step} y={PAD.t} width={s.step} height={Math.max(0, yBase - PAD.t)} class="hit"
            onpointerenter={(e) => show(e, yr)} onpointerdown={(e) => show(e, yr)}
            onpointerleave={leave(() => (tip = null))} onpointercancel={() => (tip = null)} />
    {/each}
    <line x1={PAD.l} x2={w - PAD.r} y1={yBase} y2={yBase} class="base" />
    {#each labels as label}
      <text x={label.x} y={h - 4} class="xtick tnum" class:strong={label.today} text-anchor={label.anchor}>{label.text}</text>
    {/each}
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .done { fill: var(--pending-bar); }
  /* This year, so far: the chart's one highlight. */
  .done.now { fill: var(--accent); }
  .estimated { fill: var(--pending-bar); }
  .planned { fill: none; stroke: var(--ink-1); stroke-width: 1.2; }
</style>
