<script>
  // Strength (`#/strength`): every exercise done, a card a body part, each row its rep max or its last sets;
  // an exercise's address opens it (Exercise.svelte). Reached from Stats' Strength card and a session's sets.
  import { contentRendered } from "../../navigationTiming.js";
  import { pagePayload } from "../../pageRead.svelte.js";
  import { loadStrength } from "../../pages.js";
  import { routeHash } from "../../routes.js";
  import { about, dayOf, partsOf } from "../../strengthScreen.js";
  import Fold from "../Fold.svelte";
  import LoadError from "../LoadError.svelte";
  import Skeleton from "../Skeleton.svelte";
  import Exercise from "./Exercise.svelte";

  let { at = "", refreshVersion = 0, onread = () => {} } = $props();
  const page = pagePayload({
    load: (_, signal) => loadStrength(signal), refresh: () => refreshVersion, onread: (p) => onread(p),
  });
  const data = $derived(page.data);
  const parts = $derived(data ? partsOf(data.exercises, data.today) : []);
  const exercise = $derived(at ? data?.exercises.find((e) => e.key === at) : null);
  // The folds of exercises not done in three months, by body part.
  let open = $state({});
  $effect(() => { if (data) contentRendered("strength", !page.loading && !page.error); });
</script>

{#snippet rows(list)}
  <ul class="rows">
    {#each list as e (e.key)}
      <li>
        <a class="row" href={routeHash({ kind: "strength", key: e.key })}>
          <span class="title">{e.title}</span>
          {#if e.one}
            {#each [[e.one, "1 rep max"], [e.three, "3 rep max"]] as [max, name] (name)}
              <span class="max tnum"><span class="sr">{name} </span>{about(max.load)}<i>{e.unit}</i></span>
            {/each}
          {/if}
          <span class="meta tnum">{dayOf(e.sessions[0].date, data.today)} · {e.sessions[0].sets}</span>
          <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
        </a>
      </li>
    {/each}
  </ul>
{/snippet}

{#if page.error}
  <LoadError what="your exercises" error={page.error} onretry={page.retry} retrying={page.loading} />
{/if}
{#if !data}
  {#if !page.error}<Skeleton />{/if}
{:else if exercise}
  {#key exercise.key}<Exercise {exercise} today={data.today} />{/key}
{:else if at}
  <p class="none">No sets are logged for this exercise.</p>
{:else if !parts.length}
  <section class="card group">
    <h2>No sets logged yet</h2>
    <p class="none">Log a strength session’s sets and its exercises show here.</p>
  </section>
{:else}
  <h2 class="gtitle">Strength</h2>
  {#if parts.some((part) => part.recent.some((e) => e.one))}<p class="how">Rep maxes are estimated from your sets.</p>{/if}
  <div class="page">
    {#each parts as part (part.id)}
      <section class="card group" aria-labelledby="part-{part.id}">
        <div class="head">
          <h3 id="part-{part.id}">{part.label}</h3>
          {#if part.recent.some((e) => e.one)}<span class="cols" aria-hidden="true"><span>1 rep max</span><span>3 rep max</span></span>{/if}
        </div>
        {@render rows(part.recent)}
        {#if part.earlier.length}
          <Fold open={!!open[part.id]} controls="earlier-{part.id}" ontoggle={() => (open[part.id] = !open[part.id])}>
            Not done in three months ({part.earlier.length})
          </Fold>
          <div id="earlier-{part.id}" hidden={!open[part.id]}>{@render rows(part.earlier)}</div>
        {/if}
      </section>
    {/each}
  </div>
{/if}

<style>
  /* Two stacks on a desktop, one on a phone: the browser fills the columns and never cuts a card. */
  .page { columns: 480px; column-gap: var(--space-5); width: 100%; }
  .group { break-inside: avoid; padding: var(--space-4) var(--space-5) var(--space-2); margin-bottom: var(--space-4); }
  .head { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); }
  h2, h3 { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .gtitle { margin-bottom: var(--space-4); font: 800 var(--fs-title)/1.1 var(--font-display); font-stretch: var(--display-stretch); }
  .how { margin: calc(-1 * var(--space-3)) 0 var(--space-4); font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); }
  .none { margin: var(--space-2) 0; font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
  /* The two figures' columns, before the row's 16 px arrow and its gap; the last sets take the line under them. */
  .cols { display: flex; padding-right: 24px; }
  .cols span { flex: 0 0 68px; text-align: right; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .rows { list-style: none; margin: 0; padding: 0; }
  li + li, .rows + :global(.fold) { border-top: 1px solid var(--divider); }
  .row { display: grid; grid-template-columns: minmax(0, 1fr) 68px 68px 24px; align-content: center; row-gap: 2px; min-height: 56px;
         padding: var(--space-2) 0; color: inherit; text-decoration: none; }
  .row:hover .title { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .title:not(:has(+ .max)) { grid-column: 1 / 4; }
  .title { font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0); }
  .meta { grid-column: 1 / 4; grid-row: 2; font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); }
  .max { text-align: right; font: 700 var(--fs-body)/1.2 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); white-space: nowrap; }
  .max i { margin-left: 2px; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .chev { grid-column: 4; grid-row: 1 / 3; align-self: center; justify-self: end; width: 16px; height: 16px; fill: none; stroke: var(--ink-3); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
