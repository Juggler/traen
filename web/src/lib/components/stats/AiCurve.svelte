<script module>
  // Which lines the athlete keeps on, by sport, while the app is open: a range or a chip mounts the chart anew.
  const kept = new Map();
</script>

<script>
  // The AI agents' weekly estimates of a power or pace curve (D318): one line per duration or distance at the
  // middle of each week's estimates, over a light band from the lowest to the highest. A line is always an
  // estimate and a filled dot always something done: an effort the athlete called all out, at its own value on
  // the line nearest its size (E-S307), so how close the estimates were is read by eye. A week alone, more than
  // six from the next, is a short stroke and never joined. The legend turns each line on and off, and marks the
  // ones with an all-out effort to compare with; an effort between two lines is on none, and named under them.
  // Watts read upward and a pace faster up. The line the card's number speaks for is the bold one, its newest
  // estimate the chart's one highlight.
  import { untrack } from "svelte";
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, monthTicks, niceDomain, ticks, time } from "../../stats/scale.js";
  import { monthItems, paceTicks, spreadLabels, thinLabels } from "../../stats/layout.js";
  import { estimateBefore, runsOf } from "../../stats/estimates.js";
  import { fmtDate, fullDate } from "../../dates.js";
  import { anchorWords, bare, measure } from "../../units.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 36, r: 52, t: 22, b: 20 };
  const LEAD = { bike: "20min", run: "5km" };
  /** Half the width of a week's stroke where no line reaches it, and how near a pointer picks an effort. */
  const ALONE = 4;
  const NEAR = 18;

  let on = $state(untrack(() => kept.get(data.sport) ?? data.lines.filter((l) => l.shown).map((l) => l.anchor)));
  function toggle(anchor) {
    const next = on.includes(anchor) ? on.filter((a) => a !== anchor) : [...on, anchor];
    if (!next.length) return; // the last one stays: an empty chart says nothing
    on = next;
    tip = null;
    kept.set(data.sport, next);
  }

  const lines = $derived(data.lines.filter((l) => on.includes(l.anchor)));
  const efforts = $derived(data.efforts.filter((e) => on.includes(e.anchor)));
  const between = $derived(data.efforts.filter((e) => e.anchor == null));
  const doneAt = $derived(new Set(data.efforts.map((e) => e.anchor)));

  const x = $derived(time([data.start, data.end], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const scale = $derived.by(() => {
    const vals = [...lines.flatMap((l) => l.points.flatMap((p) => [p.low, p.high])), ...efforts.map((e) => e.value)];
    if (!vals.length) return { domain: [0, 1], ticks: [] };
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const pad = Math.max((hi - lo) * 0.08, hi * 0.02);
    if (data.unit !== "W") return { domain: [lo - pad, hi + pad], ticks: paceTicks(lo - pad, hi + pad, 4) };
    const domain = niceDomain(lo - pad, hi + pad, { count: 4 });
    return { domain, ticks: ticks(domain[0], domain[1], 4) };
  });
  const y = $derived(linear(scale.domain, [h - PAD.b, PAD.t]));
  const says = (value) => measure(value, data.unit, data.sport);
  const months = $derived(thinLabels(monthItems(monthTicks(data.start, data.end, x, 34), x), { left: PAD.l, right: w - PAD.r }));

  const at = (points, side) => points.map((p) => `${x(p.date).toFixed(1)},${y(p[side]).toFixed(1)}`);
  const drawn = $derived(lines.map((line) => ({
    ...line, lead: line.anchor === LEAD[data.sport],
    runs: runsOf(line.points).map((run) => (run.length === 1
      ? { alone: true, x: x(run[0].date), y: y(run[0].value), top: y(run[0].high), foot: y(run[0].low) }
      : { path: `M${at(run, "value").join("L")}`, band: `M${[...at(run, "high"), ...at(run, "low").reverse()].join("L")}Z` })),
  })));
  // Each line's name past the axis's end, level with its newest estimate, pushed apart where two finish close together.
  const names = $derived(spreadLabels(drawn.filter((l) => l.points.length)
    .map((l) => ({ anchor: l.anchor, lead: l.lead, y: y(l.points.at(-1).value) + 4 }))));
  const newest = $derived(drawn.find((l) => l.lead)?.points.at(-1) ?? null);

  // Two numbers as one span, the lower first: the weaker watts, the faster pace.
  const span = (p) => (p.low === p.high ? "" : data.unit === "W"
    ? `, ${bare(says(p.low))} to ${bare(says(p.high))}` : `, ${bare(says(p.high))} to ${bare(says(p.low))}`);
  const agents = (n) => (n === 1 ? "1 agent" : `${n} agents`);

  function onMove(event) {
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    const px = event.clientX - box.left;
    const py = event.clientY - box.top;
    const near = efforts.map((e) => ({ e, off: Math.hypot(x(e.date) - px, y(e.value) - py) }))
      .filter((c) => c.off <= NEAR).sort((a, b) => a.off - b.off)[0]?.e;
    if (near) {
      const held = estimateBefore(data.lines.find((l) => l.anchor === near.anchor).points, near.date);
      tip = {
        x: x(near.date), y: y(near.value), title: `${near.size} all out`,
        rows: [[fullDate(near.date), says(near.value)],
               ...(held ? [[`AI, ${anchorWords(near.anchor)}`, `${says(held.value)}${span(held)}`]] : [])],
      };
      return;
    }
    const days = lines[0]?.points ?? [];
    if (!days.length) { tip = null; return; }
    const i = days.reduce((best, p, k) => (Math.abs(x(p.date) - px) < Math.abs(x(days[best].date) - px) ? k : best), 0);
    tip = {
      x: x(days[i].date), y: py, title: `${fmtDate(days[i].date)} · ${agents(days[i].agents)}`,
      rows: lines.map((l) => [anchorWords(l.anchor), `${says(l.points[i].value)}${span(l.points[i])}`]),
    };
  }
</script>

<Frame bind:w bind:h legend={[
  { label: "AI estimate", swatch: "line", tone: "var(--chart-line)" },
  { label: "Lowest to highest", swatch: "box", tone: "color-mix(in srgb, var(--chart-line) 30%, var(--surface))" },
  { label: "All out", swatch: "dot", tone: "var(--ink-0)" },
]}>
  <svg width={w} height={h} role="img" aria-label="AI-estimated {data.unit === 'W' ? 'power' : 'pace'} by week, and all-out efforts">
    <text x="0" y="11" class="unit">{data.unit === "W" ? "W" : "/km"}</text>
    {#each scale.ticks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{bare(says(t))}</text>
    {/each}
    {#each drawn as line (line.anchor)}
      <g class:lead={line.lead} data-line={line.anchor}>
        {#each line.runs as run}
          {#if run.alone}
            <rect x={run.x - ALONE} y={run.top} width={2 * ALONE} height={run.foot - run.top} class="band" />
            <line x1={run.x - ALONE} x2={run.x + ALONE} y1={run.y} y2={run.y} class="line" />
          {:else}
            <path d={run.band} class="band" />
            <path d={run.path} class="line" />
          {/if}
        {/each}
      </g>
    {/each}
    {#if newest}<circle cx={x(newest.date)} cy={y(newest.value)} r="4.5" class="end-dot" />{/if}
    {#each efforts as e}<circle cx={x(e.date)} cy={y(e.value)} r="4.5" class="effort" />{/each}
    {#each names as name (name.anchor)}
      <text x={w - PAD.r + 8} y={name.y} class="name" class:strong={name.lead}>{anchorWords(name.anchor)}</text>
    {/each}
    {#each months as m}
      <text x={m.x} y={h - 4} class="xtick" text-anchor={m.anchor}>{m.text}</text>
    {/each}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r + 8)} height={Math.max(0, h - PAD.t - PAD.b)} class="hit"
          onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
          onpointercancel={() => (tip = null)} />
  </svg>
  <Tip bind:tip width={w} height={h} />
  {#snippet key()}
    <div class="holds">
      <div class="lines" role="group" aria-label="Lines shown">
        {#each data.lines as line (line.anchor)}
          <button type="button" aria-pressed={on.includes(line.anchor)} onclick={() => toggle(line.anchor)}
                  aria-label="{anchorWords(line.anchor)}{doneAt.has(line.anchor) ? ', with an all-out effort' : ''}">
            {anchorWords(line.anchor)}{#if doneAt.has(line.anchor)}<i aria-hidden="true"></i>{/if}
          </button>
        {/each}
      </div>
    </div>
    {#if between.length}
      <p class="between">Not drawn, between two lines: {between.map((e) => `${e.size} all out, ${fullDate(e.date)}`).join("; ")}</p>
    {/if}
  {/snippet}
</Frame>

<style>
  .line { fill: none; stroke: var(--ink-2); stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round; }
  .band { fill: var(--ink-2); opacity: 0.14; }
  .lead .line { stroke: var(--chart-line); stroke-width: 2.5; }
  .lead .band { fill: var(--chart-line); opacity: 0.2; }
  .effort { fill: var(--ink-0); stroke: var(--surface); stroke-width: 1.5; }
  .name { font: 500 var(--fs-caption) var(--font-ui); fill: var(--ink-2); }
  .name.strong { font-weight: 700; fill: var(--ink-0); }
  .hit { cursor: crosshair; }
  /* The legend chooses which lines to read: the segmented control's look, more than one of them on. Its nine
     stand in one row where the card has the width, else in two. */
  .holds { container-type: inline-size; }
  .lines { display: grid; grid-template-columns: repeat(5, 1fr); border-radius: var(--r-inner);
           background: var(--surface-2); box-shadow: inset 0 0 0 1px var(--border-1); }
  button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-height: 30px; padding: 0 var(--space-1);
           border: none; border-radius: var(--r-inner); background: none; font: 600 var(--fs-caption) var(--font-ui);
           color: var(--ink-2); white-space: nowrap; cursor: pointer; touch-action: manipulation; }
  @media (pointer: coarse) { button { min-height: 44px; } }
  @container (min-width: 480px) { .lines { grid-template-columns: repeat(9, 1fr); } }
  button[aria-pressed="true"] { background: var(--surface); color: var(--ink-0); font-weight: 700;
                                box-shadow: inset 0 0 0 1.5px var(--border-control); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* The all-out effort's own dot, small: this line has something done to compare with. */
  i { width: 5px; height: 5px; border-radius: 50%; background: var(--ink-0); }
  .between { margin: 0; font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-1); }
</style>
