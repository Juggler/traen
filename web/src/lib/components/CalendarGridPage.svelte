<script>
  // The Calendar's grid, read: `/api/plan/grid` around the focus week (`weekNav.start`; none is this
  // week), through the read every screen's own payload takes (pagePayload), with the live completions
  // folded into its statuses as the phone's week folds them, so a tick in the side sheet shows on its
  // tile at once and the figures follow the refresh it starts. A step to another window keeps the shown
  // grid until the next one lands, so the steps and the sheet stay where they are.
  import { completionsFor } from "../interactions.svelte.js";
  import { mergePlanCompletions } from "../status.js";
  import { loadCalendarGrid } from "../pages.js";
  import { contentRendered } from "../navigationTiming.js";
  import { pagePayload } from "../pageRead.svelte.js";
  import { weekNav } from "../weekNav.svelte.js";
  import CalendarGrid from "./CalendarGrid.svelte";
  import LoadError from "./LoadError.svelte";
  import Skeleton from "./Skeleton.svelte";

  let { refreshVersion = 0, onread = () => {} } = $props();
  const page = pagePayload({
    key: () => weekNav.start, load: loadCalendarGrid, refresh: () => refreshVersion, onread: (p) => onread(p),
  });
  const grid = $derived(page.data ? mergePlanCompletions(page.data, completionsFor(page.stamp)) : null);
  const current = $derived(!!page.data && page.key === weekNav.start);
  $effect(() => { if (current) contentRendered("calendar", !page.loading && !page.error); });
</script>

{#if page.error}
  <LoadError what="these weeks" error={page.error} onretry={page.retry} retrying={page.loading} />
{/if}
{#if grid}
  <CalendarGrid {grid} {refreshVersion} loading={!current} />
{:else if !page.error}
  <Skeleton kind="grid" />
{/if}
