<script>
  // A standing commitment the athlete expects on this day (gap 22; m003 FEAT-008): declared by the
  // athlete, not prescribed in the plan. It has no status and no page of its own, and it is never
  // edited from here: a quiet line that says the day is not empty, never a training mark. Its line reads
  // as the plan's rows (SessionRow; DESIGN.md, Rows): its time, its distance, and how many and how long
  // each lead, and "Standing" stands at the end, where a session says its state, a word, never a
  // chip (DESIGN.md: chips only to choose), with no mark, for it has not happened. An empty place where
  // a row's chevron stands keeps that end in line with the rows around it.
  import SportGlyph from "./SportGlyph.svelte";
  import { fmtDuration } from "../durations.js";
  import { rowAmount } from "../weekView.js";

  let { commitment } = $props();
  const meta = $derived(
    // "2 × 25 min": how many and how long each, so the total before it reads as a total.
    [commitment.count > 1
      ? (commitment.duration_min ? `${commitment.count} × ${fmtDuration(commitment.duration_min / commitment.count)}`
        : `${commitment.count} times`)
      : null].filter(Boolean).join(" · "),
  );
  const time = $derived(fmtDuration(commitment.duration_min));
  const amount = $derived(time || rowAmount(commitment));
</script>

<div class="row">
  <SportGlyph sport={commitment.sport} size={24} bare muted />
  <span class="main">
    <span class="ttl">{commitment.label}</span>
    <span class="meta">
      <span class="figs">
        {#if amount}<span class="amt tnum">{amount}</span>{/if}
        {#if time && commitment.distance_label}<span class="dist tnum">{commitment.distance_label}</span>{/if}
        {#if meta}<span class="tnum">{meta}</span>{/if}
      </span>
      <span class="kind">Standing</span>
    </span>
  </span>
  <span class="go" aria-hidden="true"></span>
</div>

<style>
  /* The plan's rows' geometry in quiet ink: expected, not prescribed. */
  .row { display: flex; align-items: center; gap: var(--space-2); width: 100%; min-width: 0; min-height: 44px;
         padding: 2px var(--space-2); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  /* Two lines, as the plan's rows (SessionRow): a long title ends in an ellipsis, and the figures keep
     whole items, dropping the last that do not fit rather than wrapping to a third line. */
  .ttl { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
         font: 500 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-1); }
  .meta { display: flex; align-items: center; gap: var(--space-2); min-width: 0; white-space: nowrap;
          font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .figs { flex: 1 1 auto; display: flex; flex-wrap: wrap; align-items: center; gap: 0 var(--space-2); min-width: 0;
          height: calc(var(--fs-meta) * 1.3); overflow: hidden; }
  .figs > * { flex: 0 0 auto; }
  .figs > * + *::before { content: "·" / ""; margin-right: var(--space-2); color: var(--ink-3); }
  .kind { flex: 0 0 auto; margin-left: auto; }
  .row > :global(svg) { flex: 0 0 auto; }
  .amt { font-weight: 600; color: var(--ink-1); }
  .go { flex: 0 0 auto; width: 18px; height: 18px; }
</style>
