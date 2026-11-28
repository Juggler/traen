<script>
  // Personal bests: a short list, a row a record, each a link to the activity that set it where the
  // payload names one. The newest record, the one the card's number speaks for, is the list's one
  // highlight: the selected state's bar in the accent, and its day in ink.
  import { fullDate } from "../../dates.js";
  import { routeHash } from "../../routes.js";

  let { data } = $props();
  const rows = $derived(data.rows ?? []);
  // The server's own tie-break: the first of the newest.
  const newest = $derived(rows.reduce((best, row) => (best == null || row.date > best.date ? row : best), null));
</script>

{#snippet line(row)}
  <span class="what"><span class="metric">{row.metric}</span><span class="date tnum">{fullDate(row.date)}</span></span>
  <span class="value tnum">{row.value}</span>
{/snippet}

<ul class="list">
  {#each rows as row (row.metric)}
    <li class:newest={row === newest}>
      {#if row.activity_key}
        <a class="row" href={routeHash({ kind: "activity", key: row.activity_key })}>
          {@render line(row)}
          <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
        </a>
      {:else}
        <div class="row">{@render line(row)}</div>
      {/if}
    </li>
  {/each}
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
  .date { font: 500 var(--fs-caption)/1.25 var(--font-ui); color: var(--ink-2); }
  .value { flex: none; font: 700 var(--fs-small)/1.2 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); text-align: right; }
  .chev { flex: none; width: 14px; height: 14px; fill: none; stroke: var(--ink-3); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
