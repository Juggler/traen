<script>
  // An exercise over time: the heaviest weight of each session as dots, and where the lift has one, the one rep
  // max as it was estimated after each day that said something of it, with its likely range behind it. A max
  // lifted all out is a ring. The newest estimate, else the newest weight, is the chart's one highlight.
  import Frame from "../stats/Frame.svelte";
  import Tip from "../stats/Tip.svelte";
  import { dayNumber, fmtDate } from "../../dates.js";
  import { monthItems, thinLabels, trendAxis } from "../../stats/layout.js";
  import { leave } from "../../stats/pointer.js";
  import { linear, monthTicks, time } from "../../stats/scale.js";
  import { about, lifted, range } from "../../strengthScreen.js";

  let { exercise, today } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const PAD = { l: 36, r: 8, t: 22, b: 20 };
  const curve = $derived(exercise.curve);
  const tops = $derived(exercise.sessions.filter((s) => s.top != null).toReversed());
  // Every day drawn, each once, oldest first: what the readout walks.
  const days = $derived([...new Set([...curve, ...tops].map((p) => p.date))].sort());
  const axis = $derived(trendAxis([...tops.map((s) => s.top), ...curve.flatMap((p) => [p.low, p.high])], exercise.unit));
  const x = $derived(time([days[0] ?? today, today], [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const y = $derived(linear(axis.domain, [h - PAD.b, PAD.t]));
  const line = $derived(curve.map((p) => `${x(p.date)},${y(p.load)}`).join(" "));
  const band = $derived([...curve.map((p) => `${x(p.date)},${y(p.high)}`), ...curve.toReversed().map((p) => `${x(p.date)},${y(p.low)}`)].join(" "));
  const last = $derived(curve.at(-1) ?? null);
  const months = $derived(thinLabels(monthItems(monthTicks(days[0] ?? today, today, x, 34), x), { left: PAD.l, right: w }));
  const legend = $derived([
    ...(curve.length ? [{ label: "1 rep max and its likely range", swatch: "line", tone: "var(--chart-line)" }] : []),
    { label: "Heaviest set", swatch: "dot", tone: "var(--ink-1)" },
    ...(curve.some((p) => p.tested) ? [{ label: "Tested that day", swatch: "ring", tone: "var(--ink-0)" }] : []),
  ]);

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const day = dayNumber(x.invert(event.clientX - box.left + PAD.l));
    const date = days.reduce((a, b) => (Math.abs(dayNumber(b) - day) < Math.abs(dayNumber(a) - day) ? b : a));
    const top = tops.findLast((s) => s.date === date);
    const at = curve.find((p) => p.date === date);
    tip = {
      x: x(date), y: y(at?.load ?? top.top), title: fmtDate(date, { year: true }),
      rows: [
        ...(top ? [["Heaviest set", `${lifted(top.top)} ${exercise.unit}`]] : []),
        ...(at ? [[at.tested ? "Tested, so 1 rep max" : "1 rep max", `${about(at.load)} ${exercise.unit}, ${range(at)}`]] : []),
      ],
    };
  }
</script>

{#if days.length > 1}
  <div class="plot">
    <Frame bind:w bind:h {legend}>
      <svg width={w} height={h} role="img" aria-label="Weight lifted by date, in {exercise.unit}">
        <text x="0" y="11" class="unit">{exercise.unit}</text>
        {#each axis.ticks as t}
          <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
          <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{axis.tick(t)}</text>
        {/each}
        {#if curve.length > 1}
          <polygon points={band} class="band" />
          <polyline points={line} class="line" />
        {/if}
        {#each tops as s (s.activity_key)}<circle cx={x(s.date)} cy={y(s.top)} r="3" class="top" />{/each}
        {#each curve.filter((p) => p.tested) as p (p.date)}<circle cx={x(p.date)} cy={y(p.load)} r="6" class="tested" />{/each}
        {#if last}
          <circle cx={x(last.date)} cy={y(last.load)} r="4.5" class="end-dot" />
        {:else}
          <circle cx={x(tops.at(-1).date)} cy={y(tops.at(-1).top)} r="4.5" class="end-dot" />
        {/if}
        {#each months as m}<text x={m.x} y={h - 4} class="xtick" text-anchor={m.anchor}>{m.text}</text>{/each}
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <rect x={PAD.l} y={PAD.t} width={Math.max(0, w - PAD.l - PAD.r)} height={Math.max(0, h - PAD.t - PAD.b)} class="hit"
              onpointermove={onMove} onpointerdown={onMove} onpointerleave={leave(() => (tip = null))}
              onpointercancel={() => (tip = null)} />
      </svg>
      <Tip bind:tip width={w} height={h} />
    </Frame>
  </div>
{/if}

<style>
  .plot { height: 240px; margin-top: var(--space-5); }
  @media (min-width: 1000px) { .plot { height: 320px; } }
  .band { fill: var(--chart-line); fill-opacity: 0.12; }
  .line { fill: none; stroke: var(--chart-line); stroke-width: 2.2; stroke-linejoin: round; stroke-linecap: round; }
  .top { fill: var(--ink-1); }
  .tested { fill: none; stroke: var(--ink-0); stroke-width: 1.8; }
  .hit { cursor: crosshair; }
</style>
