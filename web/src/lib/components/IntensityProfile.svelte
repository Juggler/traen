<script>
  // A session's intensity profile (m003 FEAT-005, UX-006): one contiguous structure, each
  // segment as wide as its duration and as tall as its intensity, in the colour of the zone its
  // target sits in (the server's zone rank: grey, blue, green, amber, red, as a watch draws zones),
  // so the height and the colour say the intensity twice and the zone names on the Profile match.
  // Planned, it is the light tint a plan wears in time in zone, under a top edge in the zone's full
  // colour, so it reads as a level and the figures under it stay the loudest thing on the card;
  // a step with no zone is drawn as before, the main effort in ink and the rest in the chart grey.
  // A step without a target is hatched, and a step whose
  // target's threshold the athlete does not have yet is dotted (the main work's dots in ink), drawn
  // low and never at a guessed height, on every sport alike, so solid ink only ever means a
  // resolved main effort; the key names each once ("No target", "No current FTP test"). A step without a duration takes
  // a fixed share, outlined, labelled by the distance the plan wrote ("400 m") or as "Open", and
  // the key says why once ("No duration"); when every effort is a distance the plan wrote, the
  // row is laid out by those distances and the key says so ("Bar widths show distance"). The threshold
  // is a dashed reference line behind the segments, named in the key above them, never inside
  // the drawing, so its words never sit on a bar. The geometry and the key's words are
  // intensityProfile.js's; nothing here invents a number. `sport` names the threshold a distance needs.
  // `showTarget` puts the main effort's target under its label; the session card turns it off where
  // its main-set row above already states that target, so it is said once. `named` false keeps only
  // each step's figure under its mark (its duration, distance or set) and drops the names and the
  // target, for a screen whose step list names every step beside it (the Session screen, where the
  // names said the structure a third time; the design critics of 2026-12-02 wanted the figures kept);
  // the screen-reader line still names them. `stated` is the top-level step whose figure the card's
  // main-set row already gives ("3 × 10 min" over the bars): its mark keeps no figure, so the card says
  // the main set once and the other steps' figures stay under theirs (the design critic of 2026-12-02).
  // Drawn at one size, the opened session's card's (SessionHero).
  import { describe, heightOf, keyOf, labels, layout, placeLabels, segmentsOf } from "../intensityProfile.js";

  let { steps = [], unresolved = null, threshold = null, sport = null, showTarget = true, named = true,
        stated = null } = $props();

  const laid = $derived(layout(segmentsOf(steps), { sport }));
  // Every step, for the screen-reader line; the ones drawn, without the step the card states.
  const all = $derived(labels(steps, laid));
  const lbls = $derived(all.filter((l) => l.top !== stated));
  // The session's last step sits flush right; when that is the step the card states, no figure does.
  const ends = $derived(all.length > 1 && lbls.at(-1)?.top === all.at(-1).top);

  // Labels sit where their step starts, the last one flush right. Measured in the browser, a
  // label that would run into the next steps aside. Labels that still cannot share one row are
  // staggered over two, so every one keeps its name; past that, the names give way and the amounts
  // stay ("tight"). Staggered, the main label drops its target line (the main-set row above states
  // it), so the second row sits directly under the first.
  // Until they are measured, they keep their anchors.
  let rowWidth = $state(0);
  let labelEls = $state([]);
  let positions = $state(null);
  let stack = $state(null); // two rows: where the second starts, and how tall both are
  let tight = $state(false);
  let measuredAt = 0;
  $effect(() => {
    const width = rowWidth;
    const count = lbls.length;
    const els = labelEls.slice(0, count);
    if (!width || count < 2 || els.some((el) => !el)) { positions = null; stack = null; return; }
    if (width !== measuredAt) { measuredAt = width; if (tight) { tight = false; return; } }
    const widths = els.map((el) => el.scrollWidth);
    const placed = placeLabels(lbls.map((l) => l.x), widths, width, { rows: 2, flushLast: ends });
    if (!placed && !tight) { tight = true; return; }
    const at = placed ?? lbls.map((l, i) => ({ x: Math.max(0, Math.min(l.x * width, width - widths[i])), row: 0 }));
    if (at.some((p) => p.row === 1)) {
      // Measured without the target line, which a staggered row does not show.
      const heights = els.map((el) => el.offsetHeight - (el.querySelector(".tv")?.offsetHeight ?? 0));
      const tallest = (row) => Math.max(0, ...heights.filter((_, i) => at[i].row === row));
      const top = tallest(0) + 6;
      stack = { top, height: top + tallest(1) };
    } else {
      stack = null;
    }
    positions = at;
  });
  const HEIGHT = 88;
  // With no intensity anywhere (no threshold yet), every segment is drawn at the no-target height:
  // the drawing keeps that height and drops the empty headroom above it, so no blank card sits over
  // a flat strip.
  const peak = $derived(threshold || laid.some((s) => s.intensity != null) ? 1
    : Math.max(...laid.map((s) => s.height), 0.01));
  const barsHeight = $derived(peak === 1 ? HEIGHT : Math.max(24, Math.round(HEIGHT * peak)));
  const thresholdNote = $derived(threshold ? threshold.replace(/^Threshold pace /, "Threshold ") : null);
  // What the drawing's marks mean, each once, however many steps it holds.
  const key = $derived(keyOf(laid));
  const targeted = $derived(showTarget && named && lbls.some((l) => l.target));
  const WHY = {
    strength: "Strength is counted in sets and reps, so it has no intensity profile.",
    no_steps: "This session has no steps to draw.",
  };
</script>

{#if unresolved}
  <p class="none">{WHY[unresolved] ?? "This session has no intensity profile."}</p>
{:else if laid.length}
  <figure class="profile">
    {#if key.length || thresholdNote}
      <!-- The key, in a strip of its own above the drawing: what the hatching, the dots and the
           outline mean, how the row is laid out, and the threshold the dashed line marks. -->
      <div class="key" aria-hidden="true">
        {#each key as k (k.word)}
          <span class="item">{#if k.swatch}<span class="swatch {k.swatch}"></span>{/if}{k.word}</span>
        {/each}
        {#if thresholdNote}<span class="item thr-key"><span class="dash"></span>{thresholdNote}</span>{/if}
      </div>
    {/if}
    <div class="bars" style="height:{barsHeight}px" aria-hidden="true">
      {#if thresholdNote}<span class="thr" style="bottom:{(heightOf(1) / peak) * 100}%"></span>{/if}
      {#each laid as s, i (i)}
        {@const zoned = s.zone != null && ["main", "work", "rest"].includes(s.tone)}
        <span class="seg {s.tone}" class:missing={s.missing} class:zoned class:first={i === 0} class:last={i === laid.length - 1}
              style:--zc={zoned ? `var(--z${s.zone})` : undefined}
              style="left:{s.x * 100}%; width:{s.width * 100}%; height:{Math.min(1, s.height / peak) * 100}%"></span>
      {/each}
    </div>
    {#if lbls.length}
    <div class="labels" class:tight={tight || !named} class:figures={!named} class:staggered={!!stack} class:targeted aria-hidden="true" bind:clientWidth={rowWidth}
         style={stack ? `height:${stack.height}px` : undefined}>
      {#each lbls as l, i (l.top)}
        <span class="lbl" class:end={ends && i === lbls.length - 1} bind:this={labelEls[i]}
              style={positions ? `left:${positions[i].x}px;top:${positions[i].row ? stack?.top ?? 0 : 0}px`
                : ends && i === lbls.length - 1 ? "right:0" : `left:${l.x * 100}%`}>
          <b class="tnum">{l.value}</b><span class="nm">{l.name}</span>
          {#if showTarget && named && l.target}<span class="tv tnum">{l.target.is_relative ? l.target.relative
            : `${l.target.value} ${l.target.unit}`}</span>{/if}
        </span>
      {/each}
    </div>
    {/if}
    <figcaption class="sr">Intensity profile: {describe(all)}{thresholdNote ? `. ${thresholdNote}` : ""}{key.length ? `. ${key.map((k) => k.word).join(", ")}` : ""}</figcaption>
  </figure>
{/if}

<style>
  /* Positioned, so the screen-reader caption stays inside the figure instead of stretching the page. */
  .profile { position: relative; margin: 0; display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .key { display: flex; flex-wrap: wrap; align-items: center; column-gap: var(--space-4); row-gap: var(--space-1);
         font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .item { display: inline-flex; align-items: center; gap: var(--space-2); white-space: nowrap; }
  .thr-key { margin-left: auto; }
  .swatch { width: 14px; height: 10px; border-top: 2px solid var(--chart-2);
            background: repeating-linear-gradient(135deg, var(--border-2) 0 1px, transparent 1px 4px); }
  /* A target whose threshold is missing, as the drawing dots it. */
  .swatch.dots { background: radial-gradient(circle, var(--chart-2) 1.2px, transparent 1.6px) 0 0 / 4px 4px; }
  /* A step without a duration, as the drawing outlines it. */
  .swatch.outline { background: none; border: 1.5px dashed var(--border-control); border-bottom: none; }
  .dash { width: 18px; border-top: 1.5px dashed var(--chart-2); }
  .bars { position: relative; }
  /* The threshold: a full-width dashed hairline, drawn first so every segment covers it. */
  .thr { position: absolute; left: 0; right: 0; height: 0; border-top: 1.5px dashed var(--chart-2); }
  .seg { position: absolute; bottom: 0; background: var(--chart-2); box-shadow: inset -2px 0 0 var(--surface); }
  .seg.last { box-shadow: none; }
  .seg.first { border-top-left-radius: var(--r-bar); }
  .seg.last { border-top-right-radius: var(--r-bar); }
  .seg.main { background: var(--ink-2); }
  /* A resolved step in its zone's planned tint (ZoneCompareBar's), its level a top edge in full. */
  .seg.zoned { background: color-mix(in srgb, var(--zc) 30%, var(--surface));
               box-shadow: inset 0 3px 0 var(--zc), inset -2px 0 0 var(--surface); }
  .seg.zoned.last { box-shadow: inset 0 3px 0 var(--zc); }
  /* No target: a light hatch of hairlines under a solid chart-grey top edge, which keeps the shape at
     3:1, so a step with nothing to aim at reads as quiet ground, not as missing data. */
  .seg.no-target { background: repeating-linear-gradient(135deg, var(--border-2) 0 1px, transparent 1px 6px);
                   border-top: 2px solid var(--chart-2); }
  /* A target whose threshold is missing: dots under a solid top edge, drawn low, the height unknown. */
  .seg.relative { background: radial-gradient(circle, var(--chart-2) 1.2px, transparent 1.6px) 0 0 / 4px 4px;
                  border-top: 2px solid var(--chart-2); }
  /* The main work without its threshold: the same dots, in ink, so it still stands out as the main
     work while solid ink stays a resolved main effort's. */
  .seg.main.missing { background: radial-gradient(circle, var(--ink-2) 1.4px, transparent 1.8px) 0 0 / 4px 4px;
                      border-top: 2px solid var(--ink-2); }
  .seg.unresolved { background: transparent; border: 1.5px dashed var(--border-control); border-bottom: none;
                    box-shadow: none; }
  .labels { position: relative; height: calc(var(--fs-meta) * 1.3 * 2); }
  .lbl { position: absolute; top: 0; display: flex; flex-direction: column; white-space: nowrap;
         font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .lbl.end { align-items: flex-end; }
  /* Too many steps for their names: the durations stay; the screen-reader line keeps every name. */
  .tight .nm { display: none; }
  .labels.figures { height: calc(var(--fs-meta) * 1.3); }
  .tv { font-weight: 600; color: var(--ink-0); }
  .labels.targeted { height: calc(var(--fs-meta) * 1.3 * 3); }
  .staggered .tv { display: none; }
  .lbl b { font-weight: 600; color: var(--ink-0); }
  .none { margin: 0; font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); }
</style>
