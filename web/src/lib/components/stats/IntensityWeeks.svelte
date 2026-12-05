<script>
  // Time in three ordered bands, week by week: easy, moderate and hard minutes stacked on one axis, in
  // the zone colours of the zones each band folds (zone_minutes.py: easy is Z1-Z2, blue; moderate
  // Z3-Z4, amber; hard Z5 and up, red), so a week's hard time reads as the red it is on a watch. Easy,
  // the bulk of a usual week, is a light tint of its blue, so the rarer hard minutes are the loudest
  // mark and the three still darken as effort rises. The week still running is drawn and marked as partial
  // (chart rule 8): hatched over its stack and named "So far", once it has any. Unread minutes are never
  // stacked and never dropped: the tooltip names them, and the sentence the time left out.
  import Frame from "./Frame.svelte";
  import Hatch from "./Hatch.svelte";
  import Tip from "./Tip.svelte";
  import { barPath, linear, slots } from "../../stats/scale.js";
  import { thinLabels, weekAxis, weekMonthItems } from "../../stats/layout.js";
  import { shortDate, weekLabel } from "../../dates.js";
  import { hm } from "../../durations.js";
  import { leave } from "../../stats/pointer.js";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);
  const uid = $props.id();
  /** Easy's tint of Z2, as the bars wear it. */
  const EASY = "color-mix(in srgb, var(--z2) 45%, var(--surface))";

  const PAD = { l: 34, r: 2, t: 22, b: 20 };
  // The payload's fields, as the screen names them: low, moderate and high read easy, moderate and hard.
  const BANDS = [["low", "Easy"], ["moderate", "Moderate"], ["high", "Hard"]];
  const weeks = $derived(data.weeks ?? []);
  const total = (wk) => wk.low + wk.moderate + wk.high;
  const axis = $derived(weekAxis(data.unit, Math.max(0, ...weeks.map(total))));
  const yBase = $derived(h - PAD.b);
  const y = $derived(linear(axis.domain, [yBase, PAD.t]));
  const s = $derived(slots(weeks.length, [PAD.l, Math.max(PAD.l + 10, w - PAD.r)], 2, 24));

  const nowIndex = $derived(weeks.findIndex((wk) => wk.state === "current"));
  const labels = $derived(thinLabels([
    ...(nowIndex >= 0 && total(weeks[nowIndex]) > 0 ? [{ x: s.center(nowIndex), text: "So far", today: true }] : []),
    ...weekMonthItems(weeks.map((wk) => wk.start), s.center),
  ], { left: PAD.l, right: w }));

  /** A week's segments, bottom up, each with the 1px surface gap under it where it sits on another. */
  function stack(wk) {
    let base = 0;
    const out = [];
    for (const [key] of BANDS) {
      const value = wk[key];
      if (value > 0) {
        out.push({ key, bottom: y(base) - (base > 0 ? 1 : 0), top: y(base + value) });
        base += value;
      }
    }
    return out;
  }

  function show(event, wk) {
    const box = event.currentTarget.ownerSVGElement.getBoundingClientRect();
    tip = {
      x: event.clientX - box.left, y: event.clientY - box.top,
      title: `${weekLabel(wk.iso_week)} · ${shortDate(wk.start)}${wk.state === "current" ? " · so far" : ""}`,
      rows: [
        ...BANDS.map(([key, label]) => [label, hm(wk[key])]),
        ...(wk.unread > 0 ? [["No zone data", hm(wk.unread)]] : []),
      ],
    };
  }
</script>

<Frame bind:w bind:h legend={[
  { label: "Easy", swatch: "box", tone: EASY },
  { label: "Moderate", swatch: "box", tone: "var(--z4)" },
  { label: "Hard", swatch: "box", tone: "var(--z5)" },
]}>
  <svg width={w} height={h} role="img" aria-label="Easy, moderate and hard minutes by week">
    <defs>
      <Hatch id="partial-{uid}" />
    </defs>
    <text x="0" y="11" class="unit">{axis.name}</text>
    {#each axis.ticks as t}
      {#if t > 0}<line x1={PAD.l} x2={w - PAD.r} y1={y(t)} y2={y(t)} class="grid" />{/if}
      <text x={PAD.l - 6} y={y(t) + 4} class="ytick">{axis.tick(t)}</text>
    {/each}
    {#each weeks as wk, i}
      {@const parts = stack(wk)}
      {#each parts as part, k}
        <path d={barPath(s.x(i), s.width, part.bottom, Math.min(part.top, part.bottom - 0.5), k === parts.length - 1 ? 2 : 0)} class="seg {part.key}" />
      {/each}
      {#if wk.state === "current" && parts.length}
        <!-- The week still running: hatched over its stack, with the chart's one highlight under it. -->
        <path d={barPath(s.x(i), s.width, parts[0].bottom, parts.at(-1).top, 2)} fill="url(#partial-{uid})" />
        <rect x={s.x(i)} y={yBase + 2} width={s.width} height="2.5" class="now" />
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
  /* The zone colours of each band's zones; the 1px gap between segments is the card's own white. */
  .seg.low { fill: color-mix(in srgb, var(--z2) 45%, var(--surface)); }  /* EASY, above */
  .seg.moderate { fill: var(--z4); }
  .seg.high { fill: var(--z5); }
  .now { fill: var(--accent); }
</style>
