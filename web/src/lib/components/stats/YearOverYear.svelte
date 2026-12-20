<script>
  // Year over year, and CTL year over year. One line per year through the calendar year: a cumulative
  // total (hours, kilometres or TSS, the card's measure chip), or the CTL on each slot's last day (unit
  // "CTL"). This year in the chart's line colour (--chart-line), stopping today with today's value as
  // the chart's one highlight, and continuing dashed through the drafted weeks; earlier years in grey,
  // each named at its line's end. The chips show each sport on its own chart, never a rainbow stack.
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, niceDomain, segments, ticks } from "../../stats/scale.js";
  import { plain, thinLabels, yearEndLabels } from "../../stats/layout.js";
  import { leave } from "../../stats/pointer.js";
  import { total } from "../../units.js";
  import { addDays, dayRange, shortDate } from "../../dates.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const LAST_SLOT = 52;
  const MONTH_SLOTS = [[0, "Jan"], [13, "Apr"], [26, "Jul"], [39, "Oct"]];
  // Earlier years in ink-2 (a graphic needs 3:1 against the card): last year the thicker line, older
  // years thinner, each named at its end.
  const priorWidth = (i) => (i === priors.length - 1 ? 2 : 1.2);
  const unit = $derived(data.unit ?? "h");
  // A reading in the measure's unit: hours to a tenth, as they always read here; a distance, a load or a
  // CTL as the card's sentence says it.
  const said = (v) => (unit === "h" ? `${v.toFixed(1)} h` : total(v, unit));
  const WORDS = { h: "Cumulative hours", km: "Cumulative kilometres", TSS: "Cumulative TSS", CTL: "CTL" };

  const years = $derived(data.years ?? []);
  const drafted = $derived(data.drafted ?? []);
  const domain = $derived(niceDomain(0, Math.max(1, ...years.flatMap((yr) => yr.values.filter((v) => v != null)),
    ...drafted.filter((v) => v != null)), { count: 3, zero: true }));
  // The y-axis's ticks as Year by year writes them ("12,000"), with room on the left for the widest.
  const yTicks = $derived(ticks(domain[0], domain[1], 3));
  const PAD = $derived({ l: Math.max(34, 8 + Math.max(...yTicks.map((t) => plain(t).length)) * 6.4), r: 36, t: 22, b: 20 });
  const x = $derived(linear([0, LAST_SLOT], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const y = $derived(linear(domain, [h - PAD.b, PAD.t]));
  const priors = $derived(years.filter((yr) => !yr.current));
  const current = $derived(years.find((yr) => yr.current));
  const lastIndex = (vals) => { for (let i = vals.length - 1; i >= 0; i -= 1) if (vals[i] != null) return i; return -1; };
  const curve = (vals) => segments((vals ?? []).map((v, i) => ({ x: x(i), y: v == null ? null : y(v) })));
  const todayX = $derived(x(data.slot_today));
  const labels = $derived(thinLabels([
    { x: todayX, text: "Today", today: true },
    ...MONTH_SLOTS.map(([slot, text]) => ({ x: x(slot), text })),
  ], { left: PAD.l, right: w }));
  // A year's series on screen, split where it has no value (each piece a polyline).
  const polylines = (vals) => {
    const out = [[]];
    (vals ?? []).forEach((v, i) => (v == null ? out.push([]) : out[out.length - 1].push([x(i), y(v)])));
    return out.filter((line) => line.length > 1);
  };
  // Each line's name at its end, no name on another (yearEndLabels): earlier years' past their last
  // week, pushed apart where they finish close together; this year's beside its end dot, clear of the
  // lines and of the earlier years' names, which late in the year stand just right of it.
  const nameEnd = (yr) => {
    const i = lastIndex(yr.values);
    return i < 0 ? null : { year: yr.year, x: x(i), y: y(yr.values[i]) };
  };
  const names = $derived(yearEndLabels({
    priors: priors.map(nameEnd).filter(Boolean),
    current: current ? nameEnd(current) : null,
    lines: [...years.flatMap((yr) => polylines(yr.values)), ...polylines(drafted)],
    bounds: { left: PAD.l, top: 0, right: w, bottom: h - PAD.b },
  }));
  const endLabels = $derived(names.priors);
  const currentLabel = $derived(names.current);

  // A slot is seven days counted from 1 January (comparison.py's `slot_of`), not an ISO week, so it
  // is named by its days in this year: "1–7 Jan", the last one "31 Dec".
  const slotDays = (slot) => {
    const year = (current ?? years.at(-1))?.year ?? new Date().getFullYear();
    const first = addDays(`${year}-01-01`, slot * 7);
    const week = addDays(first, 6);
    const last = week < `${year}-12-31` ? week : `${year}-12-31`;
    return first === last ? shortDate(first) : dayRange(first, last);
  };

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const slot = Math.max(0, Math.min(LAST_SLOT, Math.round(x.invert(event.clientX - box.left + PAD.l))));
    tip = {
      x: x(slot), y: event.clientY - box.top + PAD.t,
      title: slotDays(slot),
      rows: years.map((yr) => [String(yr.year), yr.values[slot] == null ? "—" : said(yr.values[slot])])
        .concat(drafted[slot] != null && slot > data.slot_today ? [["Drafted", said(drafted[slot])]] : []),
    };
  }
</script>

<Frame bind:w bind:h>
  <svg width={w} height={h} role="img" aria-label="{WORDS[unit] ?? unit} through the year, one line per year">
    <text x="0" y="11" class="unit">{unit}</text>
    {#each yTicks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{plain(t)}</text>
    {/each}
    {#each labels as label}
      <text x={label.x} y={h - 4} class="xtick" class:strong={label.today} text-anchor={label.anchor}>{label.text}</text>
    {/each}
    <line x1={todayX} x2={todayX} y1={PAD.t} y2={h - PAD.b} class="today" />
    {#each priors as yr, i}
      {@const path = curve(yr.values)}
      <path d={path.d} class="prior" style:stroke-width={priorWidth(i)} />
      {#each path.isolated as p}<circle cx={p.x} cy={p.y} r="2" class="prior-dot" />{/each}
    {/each}
    {#each endLabels as l}<text x={l.x} y={l.y} class="end">{l.year}</text>{/each}
    {#if drafted.length}
      {@const path = curve(drafted)}
      <path d={path.d} class="drafted" />
      {#each path.isolated as p}<circle cx={p.x} cy={p.y} r="3" class="drafted-dot" />{/each}
    {/if}
    {#if current}
      {@const path = curve(current.values)}
      {@const end = lastIndex(current.values)}
      <path d={path.d} class="now" />
      {#if end >= 0}
        <circle cx={x(end)} cy={y(current.values[end])} r="4.5" class="end-dot" />
        {#if currentLabel}
          <text x={currentLabel.x} y={currentLabel.y} class="end now-label" text-anchor={currentLabel.anchor}>{current.year}</text>
        {/if}
      {/if}
    {/if}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, h - PAD.t - PAD.b)}
          class="hit" onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .today { stroke: var(--ink-3); stroke-width: 1; stroke-dasharray: 2 3; }
  .prior { fill: none; stroke: var(--ink-2); stroke-linejoin: round; }
  .prior-dot { fill: var(--ink-2); }
  .now { fill: none; stroke: var(--chart-line); stroke-width: 2.5; stroke-linejoin: round; }
  .drafted { fill: none; stroke: var(--ink-1); stroke-width: 2; stroke-dasharray: 4 3; }
  .drafted-dot { fill: var(--surface); stroke: var(--ink-1); stroke-width: 1.6; }
  .end { font: 600 var(--fs-caption) var(--font-ui); font-variant-numeric: tabular-nums; fill: var(--ink-2); paint-order: stroke;
         stroke: var(--surface); stroke-width: 3px; }
  .now-label { fill: var(--ink-0); font-weight: 800; }
</style>
