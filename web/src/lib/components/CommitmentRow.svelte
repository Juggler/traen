<script>
  // A standing commitment the athlete expects on this day (gap 22; m003 FEAT-008): declared by the
  // athlete, not prescribed in the plan. It has no status and no page of its own, and it is never
  // edited from here: a quiet line that says the day is not empty, never a training mark.
  import SportGlyph from "./SportGlyph.svelte";
  import { durationParts, fmtDuration } from "../durations.js";
  import { rowAmount } from "../weekView.js";

  let { commitment } = $props();
  const meta = $derived(
    // "2 × 25 min": how many and how long each, so the total on the right reads as a total.
    [commitment.count > 1
      ? (commitment.duration_min ? `${commitment.count} × ${fmtDuration(commitment.duration_min / commitment.count)}`
        : `${commitment.count} times`)
      : null].filter(Boolean).join(" · "),
  );
  const time = $derived(durationParts(commitment.duration_min));
  const amount = $derived(time ? null : rowAmount(commitment));
</script>

<div class="row">
  <SportGlyph sport={commitment.sport} size={24} bare muted />
  <span class="main">
    <span class="ttl">{commitment.label}</span>
    <span class="meta">
      <span class="tag">Standing</span>
      {#if meta}<span class="tnum">{meta}</span>{/if}
    </span>
  </span>
  {#if time || amount}
    <span class="amtcol">
      {#if time}<span class="amt tnum"><span class="av">{time.value}</span>{time.unit}</span>
      {:else}<span class="amt tnum">{amount}</span>{/if}
      {#if time && commitment.distance_label}<span class="dist tnum">{commitment.distance_label}</span>{/if}
    </span>
  {/if}
</div>

<style>
  /* The plan's rows' geometry in quiet ink, with a dashed tag: expected, not prescribed. */
  .row { display: flex; align-items: center; gap: var(--space-2); width: 100%; min-width: 0; min-height: 44px;
         padding: 2px var(--space-2); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .ttl { font: 500 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .meta { display: flex; flex-wrap: wrap; align-items: center; gap: 2px var(--space-2);
          font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .tag { padding: 0 var(--space-2); border: 1px dashed var(--border-control); border-radius: var(--r-chip);
         font: 600 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-2); }
  .row > :global(svg) { flex: 0 0 auto; }
  /* The time in the figures' face, as the plan's rows set it, in the quieter ink of context. */
  .amtcol { flex: 0 0 auto; display: flex; flex-direction: column; align-items: flex-end; }
  .dist { font: 600 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .amt { text-align: right; white-space: nowrap; font: 500 var(--fs-meta) var(--font-ui);
         font-variant-numeric: tabular-nums; color: var(--ink-2); }
  .av { font: var(--fw-figure) var(--fs-num)/1 var(--font-display); font-stretch: var(--display-stretch);
        font-variant-numeric: tabular-nums; color: var(--ink-1); margin-right: 3px; }
</style>
