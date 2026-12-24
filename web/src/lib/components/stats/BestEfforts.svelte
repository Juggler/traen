<script>
  // Best efforts: the chosen range's (the last 12 weeks to 2 years, stats/window.js) bold against all
  // time thin, at each duration (bike power) or
  // distance (run, read as a pace, faster up) on a log axis, the axis labelled from the anchors. The
  // one highlight is the recent effort at the anchor the card's number speaks for: 20 min on the bike,
  // 5 km on foot. Each also draws what the athlete could hold now, dashed inside its range: an
  // estimate, so never a solid line or a mark that opens anything; where no recorded effort reaches (a run's half
  // marathon) a small dot of its own gives the readout. Each point opens its activity: a mouse or a key at once, a finger on the second tap,
  // after the first has pinned its readout (stats/pointer.js, as every chart's marks that open a page).
  import { MediaQuery } from "svelte/reactivity";
  import Frame from "./Frame.svelte";
  import Tip from "./Tip.svelte";
  import { linear, log10, niceDomain, ticks } from "../../stats/scale.js";
  import { paceTicks, thinLabels } from "../../stats/layout.js";
  import { fullDate, shortDate } from "../../dates.js";
  import { hms } from "../../durations.js";
  import { anchorWords, bare, measure } from "../../units.js";
  import { leave, opener } from "../../stats/pointer.js";
  import { routeHash } from "../../routes.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  // A point's target: 44 px for a finger, a little more than the mark for a mouse.
  const coarse = new MediaQuery("(pointer: coarse)");
  const hitR = $derived(coarse.current ? 22 : 12);

  // The right edge leaves the last anchor's label room to centre under its point.
  const PAD = { l: 36, r: 20, t: 22, b: 20 };
  const LEAD = { bike: "20min", run: "5km" };
  // The anchors the axis names first: the card's own, the two ends, then the ones an athlete reads by.
  const NAMED = { bike: ["20min", "5s", "60min", "1min", "5min"], run: ["5km", "400m", "21.1km", "10km", "1km", "1mile", "3km"] };
  const curves = $derived(data.curves ?? []);
  const estimate = $derived(data.estimate ?? []);
  const alone = $derived(estimate.filter((p) => !curves.some((c) => c.points.some((q) => q.anchor === p.anchor))));
  const recent = $derived(curves.find((c) => c.period === "recent") ?? null);
  const lead = $derived(recent?.points.find((p) => p.anchor === LEAD[data.sport]) ?? null);

  const points = $derived([...curves.flatMap((c) => c.points), ...estimate]);
  const xs = $derived(points.length ? [Math.min(...points.map((p) => p.x)), Math.max(...points.map((p) => p.x))] : [1, 10]);
  const x = $derived(log10(xs, [PAD.l, Math.max(PAD.l + 10, w - PAD.r)]));
  const domain = $derived.by(() => {
    const vals = points.flatMap((p) => (p.low == null ? [p.value] : [p.low, p.high]));
    if (!vals.length) return [0, 1];
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    return data.unit === "W" ? niceDomain(lo * 0.9, hi * 1.05, { count: 3 }) : [lo * 0.95, hi * 1.04];
  });
  const y = $derived(linear(domain, [h - PAD.b, PAD.t]));
  // Power ticks on a 1-2-5 step; pace ticks on whole paces.
  const yTicks = $derived(data.unit === "W" ? ticks(domain[0], domain[1], 3) : paceTicks(domain[0], domain[1], 3));
  const path = (pts) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.x).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  const band = $derived(
    path(estimate.map((p) => ({ x: p.x, value: p.high })))
    + path(estimate.map((p) => ({ x: p.x, value: p.low })).reverse()).replace("M", "L") + "Z",
  );
  // The axis's labels from the efforts' own anchors, those it names first leading.
  const labels = $derived.by(() => {
    const anchors = new Map(points.map((p) => [p.anchor, p.x]));
    const ranked = [...NAMED[data.sport].filter((a) => anchors.has(a)), ...anchors.keys()];
    return thinLabels([...new Set(ranked)].map((a) => ({ x: x(anchors.get(a)), text: anchorWords(a) })), { left: PAD.l, right: w });
  });

  // On a touch screen the first tap on a point pins its readout and the second opens the activity;
  // a mouse click or a key opens it at once.
  const opens = opener();
  $effect(() => { if (!tip) opens.disarm(); });
  function show(event, p, c, tapped = false) {
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    const same = curves.map((curve) => {
      const q = curve.points.find((pt) => pt.anchor === p.anchor);
      // A record from before this year (all time's, or a long range's) carries its year.
      const day = curve.period === "recent" && q?.date?.slice(0, 4) === curve.end?.slice(0, 4) ? shortDate : fullDate;
      return [curve.label, q ? `${measure(q.value, data.unit, data.sport)} · ${day(q.date)}` : "—"];
    });
    const now = estimate.find((pt) => pt.anchor === p.anchor);
    if (now) {
      // The lower number first: the weaker watts, the faster pace. A run's time over the distance too.
      const each = data.unit === "W" ? [now.value, now.low, now.high] : [now.value, now.high, now.low];
      const [about, from, to] = each.map((v) => measure(v, data.unit, data.sport));
      same.push(["Estimated", `${about}, ${bare(from)} to ${bare(to)}`]);
      if (data.unit !== "W") {
        const [time, fast, slow] = each.map((v) => hms(now.x / v));
        same.push(["Time", `${time}, ${fast} to ${slow}`]);
      }
    }
    tip = {
      x: event.clientX ? event.clientX - box.left : x(p.x), y: event.clientY ? event.clientY - box.top : y(p.value),
      title: `${anchorWords(p.anchor)} · ${c.label}`,
      rows: [...same, ...(tapped && p.activity_key ? [["Tap again", "opens the activity"]] : [])],
    };
  }
</script>

<Frame bind:w bind:h legend={[
  { label: recent?.label ?? "Recent", swatch: "line", tone: "var(--chart-line)" },
  { label: "All time", swatch: "thin", tone: "var(--ink-2)" },
  ...(estimate.length ? [{ label: "Estimated now", swatch: "dash", tone: "var(--ink-1)" }] : []),
]}>
  <svg width={w} height={h} role="presentation">
    <text x="0" y="11" class="unit tnum">{data.unit === "W" ? "W" : "/km"}</text>
    {#each yTicks as t}
      <line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{bare(measure(t, data.unit, data.sport))}</text>
    {/each}
    {#each labels as label}
      <text x={label.x} y={h - 4} class="xtick tnum" text-anchor={label.anchor}>{label.text}</text>
    {/each}
    {#if estimate.length}
      <path d={band} class="range" />
      <path d={path(estimate)} class="now" />
    {/if}
    {#each alone as p}
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <g onpointerdown={() => opens.disarm()} onpointerenter={(e) => show(e, p, { label: "Estimated now" })} onpointerleave={leave(() => (tip = null))}
         onpointercancel={() => (tip = null)}>
        <circle cx={x(p.x)} cy={y(p.value)} r={hitR} class="pt-hit" />
        <circle cx={x(p.x)} cy={y(p.value)} r="2.5" class="pt alone" />
      </g>
    {/each}
    {#each [...curves].reverse() as c}
      {#if c.points.length > 1}<path d={path(c.points)} class="curve {c.period}" />{/if}
      {#each c.points as p}
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <a href={p.activity_key ? routeHash({ kind: "activity", key: p.activity_key }) : undefined}
           aria-label="{c.label}, {anchorWords(p.anchor)}: {measure(p.value, data.unit, data.sport)}"
           onpointerdown={(e) => opens.down(e)}
           onclick={(e) => { if (opens.arm(e, `${c.period}:${p.anchor}`)) show(e, p, c, true); }}
           onpointerenter={(e) => show(e, p, c)} onpointerleave={leave(() => (tip = null))}
           onpointercancel={() => (tip = null)}>
          <circle cx={x(p.x)} cy={y(p.value)} r={hitR} class="pt-hit" />
          <circle cx={x(p.x)} cy={y(p.value)} r={p === lead ? 5 : c.period === "recent" ? 3.5 : 2.5}
                  class="pt {c.period}" class:lead={p === lead} />
        </a>
      {/each}
    {/each}
  </svg>
  <Tip bind:tip width={w} height={h} />
</Frame>

<style>
  .pt-hit { fill: transparent; }
  a:focus-visible .pt { stroke: var(--ink-0); stroke-width: 2.5; }
  a:focus-visible { outline: none; }
  .range { fill: var(--ink-2); opacity: 0.12; }
  .now { fill: none; stroke: var(--ink-1); stroke-width: 1.8; stroke-dasharray: 3 3; }
  .curve { fill: none; stroke-linejoin: round; }
  .curve.recent { stroke: var(--chart-line); stroke-width: 2.5; }
  .curve.all { stroke: var(--ink-2); stroke-width: 1.2; }
  .pt { cursor: pointer; }
  .pt.recent { fill: var(--chart-line); stroke: var(--surface); stroke-width: 1.5; }
  .pt.alone { fill: var(--ink-1); }
  .pt.all { fill: var(--surface); stroke: var(--ink-2); stroke-width: 1.2; }
  /* The effort the card's number speaks for: the chart's one highlight. */
  .pt.lead { fill: var(--accent); stroke: var(--surface); stroke-width: 2; }
</style>
