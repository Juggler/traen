<script>
  // An executed activity that matched no planned session, shown on its day (m003 UX-009, FEAT-008):
  // the training happened and its load is real. Its line reads as the plan's rows (SessionRow; DESIGN.md,
  // Rows): its time and distance lead, at the same place as theirs, and the end of the line, where a
  // session says its state, says how it stands with the plan: the done mark, for it happened, and
  // "Unplanned", or "Standing" for a commitment's occurrence (a commute leg), so it never reads as the
  // plan's own done or as extra training. It opens the activity when the device recorded it, and then
  // ends in the chevron; without one an empty place keeps that end in line with the rows around it.
  import SportGlyph from "./SportGlyph.svelte";
  import StateMark from "./StateMark.svelte";
  import { openActivity } from "../activityNav.svelte.js";
  import { fmtDuration } from "../durations.js";
  import { rowAmount } from "../weekView.js";

  let { activity, dayId = null } = $props();
  const standing = $derived(Boolean(activity.commitment_label));
  const sport = $derived(["run", "bike", "swim", "strength"].includes(activity.sport) ? activity.sport : "other");
  const title = $derived(activity.commitment_label ?? activity.title ?? `Unplanned ${activity.sport}`);
  const time = $derived(fmtDuration(activity.duration_min));
  const amount = $derived(time || rowAmount(activity));
</script>

{#snippet inner()}
  <SportGlyph {sport} size={24} bare muted />
  <span class="main">
    <span class="ttl">{title}</span>
    <span class="meta">
      <span class="figs">
        {#if amount}<span class="amt tnum">{amount}</span>{/if}
        {#if time && activity.distance_label}<span class="dist tnum">{activity.distance_label}</span>{/if}
      </span>
      <span class="st"><StateMark mark="done" />{standing ? "Standing" : "Unplanned"}</span>
    </span>
  </span>
  {#if activity.activity_key}<svg class="go" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  {:else}<span class="go" aria-hidden="true"></span>{/if}
{/snippet}

{#if activity.activity_key}
  <button class="row" aria-describedby={dayId ?? undefined} onclick={() => openActivity(activity.activity_key)}>{@render inner()}</button>
{:else}
  <div class="row">{@render inner()}</div>
{/if}

<style>
  /* The plan's rows' geometry, in quieter ink: context, not the plan's prescription. */
  .row { display: flex; align-items: center; gap: var(--space-2); width: 100%; min-width: 0; min-height: 44px;
         padding: 2px var(--space-2); border: none; border-radius: var(--r-input); background: none;
         text-align: left; }
  button.row { cursor: pointer; }
  button.row:hover .ttl { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  button.row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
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
  /* A word, never a chip (DESIGN.md: chips only to choose); the mark keeps the done colour and the word the
     line's quiet ink, so it never outweighs the plan's Done (the design critic of 2026-12-03). */
  .st { flex: 0 0 auto; margin-left: auto; display: inline-flex; align-items: center; gap: var(--space-1); }
  .dist { font-variant-numeric: tabular-nums; }
  .row > :global(svg) { flex: 0 0 auto; }
  .amt { font-variant-numeric: tabular-nums; font-weight: 600; color: var(--ink-1); }
  .go { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2;
        stroke-linecap: round; stroke-linejoin: round; }
</style>
