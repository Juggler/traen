<script>
  import { routeHash } from "../routes.js";

  let { progression } = $props();
  const points = $derived(progression?.points ?? []);
  const min = $derived(points.length ? Math.min(...points.map((point) => point.top_load)) : 0);
  const max = $derived(points.length ? Math.max(...points.map((point) => point.top_load)) : 0);
  const span = $derived(Math.max(1, max - min));
  const xy = $derived(points.map((point, index) => ({
    ...point,
    x: points.length === 1 ? 50 : 6 + (index / (points.length - 1)) * 88,
    y: 29 - ((point.top_load - min) / span) * 22,
  })));
  const line = $derived(xy.map((point) => `${point.x},${point.y}`).join(" "));
</script>

{#if points.length >= 2}
  <figure class="trend">
    <figcaption class="copy">
      <span class="eyebrow">Progression</span>
      <span class="takeaway">{progression.takeaway}</span>
      <a href={routeHash({ kind: "strength", key: progression.exercise })}>Rep max and history</a>
    </figcaption>
    <svg viewBox="0 0 100 36" role="img" aria-label={progression.takeaway}>
      <polyline points={line} fill="none" stroke="var(--sport-strength)" stroke-width="2" vector-effect="non-scaling-stroke" />
      {#each xy as point}
        <circle cx={point.x} cy={point.y} r="2.5" fill="var(--surface)" stroke="var(--sport-strength)" stroke-width="1.5">
          <title>{point.date}: {point.top_load} {progression.load_unit} × {point.top_reps}</title>
        </circle>
      {/each}
    </svg>
  </figure>
{/if}

<style>
  .trend { display: grid; grid-template-columns: minmax(0, 1fr) 132px; gap: var(--space-4); align-items: center;
           margin: var(--space-3) 0 0; padding: var(--space-3); background: var(--surface-2); border-radius: var(--r-inner); }
  .copy { min-width: 0; }
  .eyebrow { display: block; font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .takeaway { display: block; margin-top: 2px; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-0); }
  a { display: inline-flex; align-items: center; min-height: 44px; margin-bottom: calc(-1 * var(--space-2));
      font: 600 var(--fs-small) var(--font-ui); color: var(--ink-0);
      text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  svg { width: 100%; height: 46px; overflow: visible; }
  @media (max-width: 520px) { .trend { grid-template-columns: 1fr 104px; } }
</style>
