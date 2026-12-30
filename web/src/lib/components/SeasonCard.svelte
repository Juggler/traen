<script>
  // The season, on a Today wide enough for it (DESIGN.md, "Desktop"): how long until the race the season
  // aims at (`seasonGlance`, planScreen.js), the season's line, the phase today is in and its week, the
  // phase after it, the other goals ahead and the ongoing ones; "Open plan" goes to the Plan, where the rest is. It reads the
  // Plan's own page (`/api/plan`, stored by the server until the plan changes) when it mounts and on each
  // refresh, and tells Today whether the plan has a season (`onseason`), so a column left without a card
  // is not drawn. Nothing here writes.
  import FigureBlock from "./FigureBlock.svelte";
  import SeasonLine from "./SeasonLine.svelte";
  import { pagePayload } from "../pageRead.svelte.js";
  import { loadPlan } from "../pages.js";
  import { hasLine, seasonGlance } from "../planScreen.js";
  import { dayRange, fmtDate } from "../dates.js";
  import { goTo } from "../routes.js";
  import { capitalised } from "../words.js";

  let { refreshVersion = 0, onseason = () => {} } = $props();
  const page = pagePayload({ load: (_, signal) => loadPlan(signal), refresh: () => refreshVersion, onread: () => {} });

  const season = $derived(page.data?.season ?? null);
  const today = $derived(page.data?.today ?? null);
  const glance = $derived(season && today ? seasonGlance(season, today) : null);
  // Whether there is a season to show, once the read has answered; a failed read keeps what was shown.
  $effect(() => {
    if (page.loaded) onseason(!!(season && (season.phases.length || season.goals.length)));
    else if (page.error && !page.data) onseason(false);
  });
  const raceCaption = (g) => [`to ${g.title}`, `${g.priority} race`, fmtDate(g.on)];
</script>

{#if glance}
  <section class="card season" aria-labelledby="season-h">
    <div class="head">
      <h2 class="h" id="season-h">{hasLine(season) ? "Season" : "Goals"}</h2>
      <button type="button" class="go" onclick={() => goTo({ kind: "mode", mode: "plan" })}>Open plan</button>
    </div>
    {#if glance.race?.until}
      <FigureBlock value={glance.race.until.value} unit={glance.race.until.unit} caption={raceCaption(glance.race)} size="normal" />
    {/if}
    {#if hasLine(season)}<SeasonLine {season} {today} />{/if}
    <ul class="rows">
      {#if glance.phase}
        <li><span class="ititle">{glance.phase.title}</span>
            <span class="state tnum">Week {glance.phase.week} of {glance.phase.weeks}</span></li>
      {/if}
      {#if glance.next}
        <li><span class="ititle">{glance.next.title}</span>
            <span class="d tnum">Next · {dayRange(glance.next.starts_on, glance.next.ends_on)}</span></li>
      {/if}
      {#each glance.goals as g (g.id)}
        <li><span class="ititle"><svg class="gmark" class:a={g.priority === "A"} viewBox="0 0 12 10" aria-hidden="true"><path d="M6 1 11 9H1z" /></svg>{g.title}</span>
            <span class="d tnum">{[`${g.priority} race`, fmtDate(g.on), g.until ? `${g.until.value} ${g.until.unit}` : null].filter(Boolean).join(" · ")}</span></li>
      {/each}
      {#each glance.ongoing as g (g.id)}
        <li><span class="ititle">{g.title}</span>
            <span class="d tnum">{capitalised(g.goal_type)} · review {fmtDate(g.review_on)}</span></li>
      {/each}
    </ul>
  </section>
{:else if !page.loaded && !page.error}
  <!-- Its place, held still while the plan's read arrives (UX-015). -->
  <div class="card hold" aria-hidden="true"></div>
{/if}

<style>
  .card { padding: var(--space-4) var(--space-5) var(--space-3); }
  .hold { height: 344px; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px;
          margin-top: calc(-1 * var(--space-2)); }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .go { min-height: 44px; padding: 0 var(--space-1); background: none; border: none; cursor: pointer;
        font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .go:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .season > :global(.fig) { margin: var(--space-1) 0 var(--space-2); }
  .rows { list-style: none; margin: 0; padding: 0; }
  .rows > li { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3);
               padding: var(--space-3) 0; min-width: 0; }
  .rows > li + li { border-top: 1px solid var(--divider); }
  .ititle { font: 600 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; min-width: 0; }
  .state { flex: 0 0 auto; font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-0); white-space: nowrap; }
  .d { flex: 0 0 auto; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .gmark { width: 12px; height: 10px; margin-right: var(--space-2); fill: none; stroke: var(--ink-0); stroke-width: 1.5; }
  .gmark.a { fill: var(--ink-0); }
</style>
