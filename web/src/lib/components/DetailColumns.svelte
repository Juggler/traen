<script>
  // How an opened session or activity is laid out, its parts handed in as snippets. One column on a phone:
  // the `card`, then everything else as sections of one sheet divided by hairlines (DESIGN.md, principle 1:
  // an object is a card, a screen is a sheet). On a desktop (this container's own width, so the Calendar's
  // side sheet stays one column):
  //
  // - Not `spread` (a session to do, or a strength session): the card held in view while it fits
  //   (holdInView.js), and the sheet (`main`) scrolling beside it.
  // - `spread` (a recording is on the screen): `main`, what happened, takes the wide side with every other
  //   figure (`more`) under it, and what the athlete adds (`own`) and the `plan` stand under the card, so the
  //   result, the chart and the questions share the first screenful. On a very wide one the plan has a
  //   column of its own, beside what came of it. A phone reads them in the order card, main, own, more, plan.
  //
  // `main` stays mounted when `spread` changes: it holds the session's action, which keeps its focus. A
  // section of it marked `later` reads after what the athlete adds, on a phone and a desktop alike.
  //
  // With nothing in `main` but figures (a club swim, of which the watch kept the totals), `own` takes the
  // wide side over them: the questions are what such a session has, not a wide card with one figure in it.
  import { holdInView } from "../holdInView.js";

  let { spread = false, card, main, more = null, own = null, plan = null } = $props();
</script>

<div class="cols" class:spread class:three={!!plan}>
  <div class="held" {@attach holdInView}>{@render card()}</div>
  <div class="sheet">
    <div class="part main">
      {@render main()}
      {#if spread && more}<div class="part more">{@render more()}</div>{/if}
    </div>
    {#if spread}
      {#if own}<div class="part own">{@render own()}</div>{/if}
      {#if plan}<div class="part plan">{@render plan()}</div>{/if}
    {/if}
  </div>
</div>

<style>
  .cols { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  .part { display: flex; flex-direction: column; min-width: 0; }
  .main { display: contents; }
  .more, .main > :global(.later) { order: 1; }
  .plan { order: 2; }
  /* The record heads the sheet where the recording had nothing to draw: no hairline over it. */
  .main:not(:has(> :not(.more))) + .own { background-image: none; }

  @container (min-width: 880px) {
    .cols { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: var(--space-5); align-items: start; }
    .held:global([data-held]) { position: sticky; top: 0; }
    /* Each column is as long as it is: the last row takes the difference, so no gap opens in either. */
    .spread { grid-template-rows: auto auto 1fr; row-gap: var(--space-4); }
    .spread .held:global([data-held]) { position: static; }
    .spread .sheet { display: contents; }
    .spread .main, .own, .plan { display: flex; background: var(--surface); border-radius: var(--r-card); box-shadow: var(--shadow-card); }
    .spread .main { grid-column: 2; grid-row: 1 / -1; }
    .own { grid-column: 1; }
    .plan { grid-column: 1; }
    .more { order: 0; }
    .more:first-child { background-image: none; }
    .spread:not(:has(> .sheet > .main > :not(.more))) .own { grid-column: 2; grid-row: 1; }
    .spread:not(:has(> .sheet > .main > :not(.more))) .main { grid-row: 2 / -1; }
  }
  @container (min-width: 1500px) {
    .spread { grid-template-rows: auto 1fr; }
    .spread.three { grid-template-columns: minmax(0, 4fr) minmax(0, 7fr) minmax(0, 4fr); }
    .spread .plan { grid-column: 3; grid-row: 1 / -1; }
  }
</style>
