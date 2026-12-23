<script>
  // Per-set planned-vs-executed: each prescribed set with its rep count, a row of per-rep outcome
  // dots (on target / under / over / missed / extra / not reached, the graded-protocol rungs above
  // its stop criterion), and the same outcomes in words, so the colour never says it alone
  // (m003 UX-014). The payoff of the structured-authoring contract: planned and executed meet in
  // one table, no prose parsing.
  import { outcomeTone } from "../status.js";
  import { outcomeSummary } from "../sessionView.js";

  let { sets = [] } = $props();
  const label = (o) => o.replace(/_/g, " ");
</script>

{#if sets.length}
  <div class="sets">
    <p class="cap">Sets, planned and done</p>
    <ul>
      {#each sets as s, i (i)}
        <li class="set">
          <span class="name">{s.label ?? (s.planned_count ? `Set ${i + 1}` : "Beyond the plan")}</span>
          <span class="count tnum">{#if s.planned_count}{s.actual_count} of {s.planned_count}{/if}</span>
          <span class="dots" aria-hidden="true">
            {#each s.outcomes as o, j (j)}<span class="dot" style="background:{outcomeTone(o)}" title={label(o)}></span>{/each}
          </span>
          {#if s.outcomes.length}<span class="words">{outcomeSummary(s.outcomes)}</span>{/if}
        </li>
      {/each}
    </ul>
  </div>
{/if}

<style>
  .sets { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .cap { margin: 0; }
  ul { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; }
  .set { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; column-gap: var(--space-3);
         row-gap: 2px; padding: var(--space-2) 0; border-top: 1px solid var(--divider); }
  .name { min-width: 0; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .count { font: 700 var(--fs-ui) var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); text-align: right; }
  .dots { display: inline-flex; gap: var(--space-1); flex-wrap: wrap; }
  .dot { width: 10px; height: 10px; border-radius: 50%; }
  .words { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); text-align: right; }
</style>
