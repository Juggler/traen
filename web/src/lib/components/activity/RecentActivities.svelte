<script>
  // A compact "recent activities" card for the Today screen — the ledger's most
  // recent entries, today's among them (the card above it says the session, this row opens what
  // was recorded). Every completed activity (planned or not) is reachable here, the rest by See all.
  import { untrack } from "svelte";
  import ActivityRow from "./ActivityRow.svelte";
  import LoadError from "../LoadError.svelte";
  import { activityStore, loadActivityIndex } from "../../activity.svelte.js";
  import { goTo } from "../../routes.js";

  let { limit = 5 } = $props();

  // On mount and after each refresh (`indexEpoch`): the store skips a list read since the last one.
  $effect(() => { void activityStore.indexEpoch; untrack(() => loadActivityIndex(60)); });

  // A failed first read leaves the index empty and nothing re-triggers the effect above, so the
  // error state carries a retry (LoadError, as the Activities list does) that forces a re-read.
  let retrying = $state(false);
  async function retry() {
    if (retrying) return;
    retrying = true;
    try { await loadActivityIndex(60, true); } finally { retrying = false; }
  }

  const rows = $derived(activityStore.index.slice(0, limit));
</script>

{#if !rows.length && activityStore.indexError}
  <LoadError what="your recent activities" error={activityStore.indexError} onretry={retry} {retrying} />
{:else if rows.length}
  <div class="card">
    <div class="caprow">
      <h2 class="h">Recent activities</h2>
      <button class="all" onclick={() => goTo({ kind: "activities" })}>See all</button>
    </div>
    <div class="list">
      {#each rows as a (a.key)}<ActivityRow activity={a} />{/each}
    </div>
  </div>
{/if}

<style>
  .card { padding: var(--space-3) var(--space-5) var(--space-3); }
  .caprow { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .h { margin: 0; font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .all { min-height: 44px; padding: 0 var(--space-1); background: none; border: none; cursor: pointer;
         font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .all:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .list { display: flex; flex-direction: column; }
</style>
