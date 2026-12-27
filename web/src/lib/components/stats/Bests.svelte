<script>
  // Personal bests, and the Strength card's exercises: a short list, a row a record, each a link to the activity
  // that set it, or to its exercise, where the payload names one. An exercise's row says what was lifted on its last
  // day, in full, and beside it the one rep max worked out from it, as an estimate ("≈"); the list ends in the way to
  // them all. The newest record, the one the card's number speaks for, is the list's one highlight: the selected
  // state's bar in the accent, and its day in ink.
  import { fullDate, shortDate } from "../../dates.js";
  import { routeHash } from "../../routes.js";
  import { count } from "../../words.js";

  let { data } = $props();
  const rows = $derived(data.rows ?? []);
  const opens = (row) => (row.exercise ? { kind: "strength", key: row.exercise }
    : row.activity_key ? { kind: "activity", key: row.activity_key } : null);
  // The server's own tie-break: the first of the newest; of the exercises, the first with a rep max.
  const newest = $derived(data.exercises ? rows.find((row) => row.value) : rows.reduce((best, row) => (best == null || row.date > best.date ? row : best), null));
</script>

{#snippet line(row)}
  <span class="what"><span class="metric">{row.metric}</span><span class="date tnum">{row.last ? `${shortDate(row.date)} · ${row.last}` : fullDate(row.date)}</span></span>
  {#if row.value}<span class="value tnum">{#if row.last}<span class="sr">Estimated 1 rep max: </span>{/if}{row.value}</span>{/if}
{/snippet}

{#snippet chevron()}<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>{/snippet}

<ul class="list">
  {#each rows as row (row.exercise ?? row.metric)}
    <li class:newest={row === newest}>
      {#if opens(row)}
        <a class="row" href={routeHash(opens(row))}>
          {@render line(row)}
          {@render chevron()}
        </a>
      {:else}
        <div class="row">{@render line(row)}</div>
      {/if}
    </li>
  {/each}
  {#if data.exercises}
    <li>
      <a class="row" href={routeHash({ kind: "strength", key: null })}>
        <span class="what"><span class="metric">All {count(data.exercises, "exercise")}</span></span>{@render chevron()}
      </a>
    </li>
  {/if}
</ul>

<style>
  .list { list-style: none; margin: 0; padding: 0; height: 100%; display: flex; flex-direction: column; }
  li { display: flex; flex: 0 1 56px; min-height: 0; border-bottom: 1px solid var(--divider); }
  li > * { flex: 1; min-width: 0; }
  li:last-child { border-bottom: none; }
  li.newest { box-shadow: inset 3px 0 0 var(--accent); }
  li.newest .date { color: var(--ink-0); }
  .row { display: flex; align-items: center; gap: var(--space-2); min-height: 40px; padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3);
         color: inherit; text-decoration: none; }
  @media (pointer: coarse) { .row { min-height: 44px; } }
  a.row:hover { background: var(--surface-2); }
  a.row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-bar); }
  .what { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; }
  .metric { font: 600 var(--fs-small)/1.2 var(--font-ui); color: var(--ink-0); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .date { font: 500 var(--fs-caption)/1.25 var(--font-ui); color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .value { flex: none; font: 700 var(--fs-small)/1.2 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); text-align: right; }
  .chev { flex: none; width: 14px; height: 14px; fill: none; stroke: var(--ink-3); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
