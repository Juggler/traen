<script>
  // An executed activity that matched no planned session, shown on its day (m003 UX-009, FEAT-008):
  // the training happened and its load is real. A commitment's occurrence (a commute leg) is tagged
  // "Standing", so it never reads as extra training; anything else is tagged "Unplanned". It opens
  // the activity when the device recorded it.
  import SportGlyph from "./SportGlyph.svelte";
  import StateMark from "./StateMark.svelte";
  import { openActivity } from "../activityNav.svelte.js";
  import { durationParts } from "../durations.js";
  import { rowAmount } from "../weekView.js";

  let { activity, dayId = null } = $props();
  const standing = $derived(Boolean(activity.commitment_label));
  const sport = $derived(["run", "bike", "swim", "strength"].includes(activity.sport) ? activity.sport : "other");
  const title = $derived(activity.commitment_label ?? activity.title ?? `Unplanned ${activity.sport}`);
  const time = $derived(durationParts(activity.duration_min));
  const amount = $derived(time ? null : rowAmount(activity));
</script>

{#snippet inner()}
  <SportGlyph {sport} size={24} bare muted />
  <span class="main">
    <span class="ttl">{title}</span>
    <span class="meta">
      <span class="st"><StateMark mark="done" />Done</span>
      <span class="tag">{standing ? "Standing" : "Unplanned"}</span>
    </span>
  </span>
  {#if time || amount}
    <span class="amtcol">
      {#if time}<span class="amt tnum"><span class="av">{time.value}</span>{time.unit}</span>
      {:else}<span class="amt tnum">{amount}</span>{/if}
      {#if time && activity.distance_label}<span class="dist tnum">{activity.distance_label}</span>{/if}
    </span>
  {/if}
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
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .ttl { font: 500 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .meta { display: flex; flex-wrap: wrap; align-items: center; gap: 2px var(--space-2);
          font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .st { display: inline-flex; align-items: center; gap: var(--space-1); font-weight: 600; color: var(--done-ink); }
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
