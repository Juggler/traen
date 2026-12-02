<script>
  // How a session went against its plan (m003 TASK-011), on the Session screen and on the Activity
  // screen of the activity that did it: the execution score, then a small table of planned against
  // done per metric, and the honest states: missed, and "logged manually" (a real self-reported
  // activity row, duration and load shown, no device recording to score against). Never
  // judgmental: the numbers state what happened, in ink, and the tone stays neutral.
  import FigureBlock from "./FigureBlock.svelte";
  import { deltaRows, scoreCaption, scoreParts } from "../sessionView.js";

  // `execution`: the session's or the activity's comparison, present once the activity is in;
  // `status`: the session's. `marked`: just marked done, no page read since holds the activity yet
  // (SessionPage's overlay). `plannedDistance`: the plan's own distance, for a distance row the
  // comparison has no plan for. `omit`: the metrics the screen already states elsewhere (the
  // Session card's done duration), so the result is said once.
  let { execution: ex = null, status, sport = null, marked = false, plannedDistance = null, omit = [] } = $props();
  // A manual activity row (dashboard mark / log_activity): real deltas, no device data.
  const manualLogged = $derived(ex?.no_device_data);
  const strengthLogged = $derived(ex?.strength);
  const optimistic = $derived(!ex && marked);
  // The rows, planned against done (sessionView's deltaRows): durations in the app's one format,
  // and a missing side a dash that says why. A MANUAL strength completion materialises its
  // activity FROM the plan, so an untouched session would read "25 min, 25 min": deltaRows drops
  // the equal rows there (gated on provenance: a device sync can carry a strength summary too, and
  // there hitting the plan exactly IS the finding).
  const rows = $derived(deltaRows(ex, { omit, plannedDistance }));
  // A score of one part names it in its caption ("Execution score · duration only"); one of
  // several lists them, each out of 100.
  const caption = $derived(scoreCaption(ex?.components));
  // A score of one part that the screen states is that figure again ("100 of 100 · duration only" over
  // "Duration 22 → 24", or under the Session card's "24 min, planned 22 min", which `omit` names): it is
  // left out and the figure says it (the design critic of 2026-12-02; read back on production). A score of
  // several parts, or of one the screen does not state, leads.
  const stated = (name) => omit.includes(name) || rows.some((d) => d.metric === name);
  const scored = $derived(ex?.score != null
    && !((ex.components?.length ?? 0) === 1 && stated(ex.components[0].name)));
  const parts = $derived((ex?.components?.length ?? 0) > 1 ? scoreParts(ex.components) : []);
  const statusWord = $derived(
    status === "partial" ? "Cut short"
    : status === "modified" ? "Done differently"
    : null
  );
</script>

{#if status === "missed"}
  <!-- Only what is known: the payload carries nothing about the plan after the miss. -->
  <p class="quiet">Not completed.</p>
{:else if optimistic}
  <p class="quiet">Marked completed. It is being logged now.</p>
{:else if ex}
  <div class="wrap">
    {#if strengthLogged}
      <!-- The athlete logged these sets: the screen does not tell them so (DESIGN.md, principle 7). -->
      <p class="quiet">{ex.strength.statement}</p>
    {:else if manualLogged && sport === "swim"}
      <!-- A swim's load is its minutes times one rate, whatever was reported (traen/swim_load.py). -->
      <p class="quiet">Logged manually: the duration is what you reported and the load is estimated from it, with no device data to compare.</p>
    {:else if manualLogged}
      <p class="quiet">Logged manually: the duration and load are what you reported, with no device data to compare.</p>
    {:else if statusWord || scored}
      <div class="headline">
        {#if scored}
          <FigureBlock value={Math.round(ex.score)} unit="of 100" {caption} size="normal" />
        {/if}
        {#if statusWord}<p class="word">{statusWord}</p>{/if}
      </div>
      {#if parts.length}
        <!-- What the score is made of, each part named by what it measures, out of 100. -->
        <dl class="parts">
          {#each parts as p (p.name)}
            <div><dt>{p.name}</dt><dd class="tnum">{p.value} <span class="of">of 100</span></dd></div>
          {/each}
        </dl>
      {/if}
    {/if}
    {#if rows.length}
      <table class="deltas">
        <thead><tr><th scope="col"><span class="sr">Measure</span></th><th scope="col">Planned</th><th scope="col">Done</th></tr></thead>
        <tbody>
          {#each rows as d (d.metric)}
            <tr>
              <th scope="row">{d.label}</th>
              <td class="tnum planned">{#if d.planned}{d.planned}{:else}<span aria-hidden="true">—</span><span class="sr">Not planned</span>{/if}</td>
              <td class="tnum">{#if d.done}{d.done}{:else}<span aria-hidden="true">—</span><span class="sr">Not recorded</span>{/if}{#if d.delta}<span class="delta">{d.delta}</span>{/if}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </div>
{/if}

<style>
  .wrap { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .headline { display: flex; align-items: flex-end; gap: var(--space-5); flex-wrap: wrap; }
  .word { margin: 0; padding-bottom: var(--space-1); font: 600 var(--fs-ui) var(--font-ui); color: var(--warn); }
  .parts { margin: 0; display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-5); }
  .parts > div { display: flex; flex-direction: column; gap: 2px; }
  .parts dt { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .parts dd { margin: 0; font: 700 var(--fs-lead) var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .of { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .deltas { width: 100%; border-collapse: collapse; font: 500 var(--fs-ui) var(--font-ui); }
  .deltas th, .deltas td { padding: var(--space-2) 0; text-align: left; border-top: 1px solid var(--divider); }
  .deltas thead th { padding-top: 0; border-top: none; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .deltas tbody th { font-weight: 500; color: var(--ink-2); width: 34%; }
  .deltas td { font-weight: 700; font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .deltas td.planned { font-weight: 500; color: var(--ink-1); }
  .delta { margin-left: var(--space-2); font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .quiet { margin: 0; font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
