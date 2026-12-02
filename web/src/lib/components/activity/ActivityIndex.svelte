<script>
  // The full recent-activities list (route #/activities). Sport-filterable.
  import ActivityRow from "./ActivityRow.svelte";
  import Skeleton from "../Skeleton.svelte";
  import LoadError from "../LoadError.svelte";
  import { activityStore, loadActivityIndex } from "../../activity.svelte.js";
  import { pageRead } from "../../pageRead.svelte.js";
  import { contentRendered } from "../../navigationTiming.js";

  let { refreshVersion = 0, onread = () => {} } = $props();
  let ready = $state(false);
  // A failed read shows LoadError with a retry (as Calendar does), above the list it still holds.
  let reading = $state(false);
  // The store keeps a list at least this wide from an earlier read, so opening the screen asks the
  // server only when it holds none; a refresh marks it stale first (invalidateActivityIndex), and
  // a retry asks again.
  const page = pageRead({
    refresh: () => refreshVersion, onread: (p) => onread(p),
    read: async (_, { current, live, retried }) => {
      ready = false;
      reading = true;
      const ok = await loadActivityIndex(120, retried, current);
      if (live()) { ready = ok; reading = false; }
      return ok;
    },
  });

  let filter = $state("all");
  const FILTERS = [
    { id: "all", label: "All" }, { id: "run", label: "Run" },
    { id: "bike", label: "Bike" }, { id: "swim", label: "Swim" }, { id: "strength", label: "Strength" },
  ];
  const rows = $derived(
    filter === "all" ? activityStore.index : activityStore.index.filter((a) => a.sport === filter)
  );
  const loaded = $derived(ready || activityStore.index.length > 0);
  $effect(() => { if (loaded) contentRendered("activities", ready); });
</script>

<div class="wrap">
  <div class="top">
    <!-- The top bar holds the screen's h1. -->
    <h2 class="h">Recent activities</h2>
    <div class="filters" role="group" aria-label="Filter by sport">
      {#each FILTERS as f (f.id)}
        <button class="f" class:on={filter === f.id} aria-pressed={filter === f.id} onclick={() => (filter = f.id)}>{f.label}</button>
      {/each}
    </div>
  </div>

  {#if activityStore.indexError}
    <div class="failed">
      <LoadError what="your activities" error={activityStore.indexError} onretry={page.retry} retrying={reading} />
    </div>
  {/if}
  {#if !loaded}
    {#if !activityStore.indexError}<Skeleton />{/if}
  {:else if !rows.length}
    <p class="empty serif">No activities recorded for this sport.</p>
  {:else}
    <div class="list card">
      {#each rows as a (a.key)}<ActivityRow activity={a} detail />{/each}
    </div>
  {/if}
</div>

<style>
  /* Today's column, as its recent activities list (desktop review 2026-12-02). */
  .wrap { flex: 1; min-height: 0; overflow: auto; max-width: 640px; margin: 0 auto; width: 100%; }
  .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
  .h { margin: 0; font: 700 20px var(--font-ui); color: var(--ink-0); }
  .filters { display: inline-flex; flex-wrap: wrap; gap: var(--space-2); }
  .f { background: none; border: 1px solid var(--border-control); color: var(--ink-2); cursor: pointer;
       font: 600 12px var(--font-ui); min-height: 44px; min-width: 44px; padding: 0 12px; border-radius: 8px; }
  .f.on { background: var(--dark-surface); color: var(--dark-fg); border-color: var(--dark-surface); }
  .f:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .empty { padding: 30px 4px; color: var(--ink-3); }
  .failed { margin-bottom: var(--space-4); }
  /* The rows' measure is the list's own (ActivityRow's `detail`): their text starts 15 px in. */
  .list { display: flex; flex-direction: column; padding: 7px 11px; }
</style>
