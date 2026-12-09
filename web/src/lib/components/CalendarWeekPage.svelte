<script>
  // The Calendar below 1360 px (CalendarPage chooses): one week, read by its Monday (`weekNav.start`).
  import { completionsFor } from "../interactions.svelte.js";
  import { mergePlanCompletions } from "../status.js";
  import { loadCalendarWeek } from "../pages.js";
  import { calendarPlan } from "../weekView.js";
  import { contentRendered } from "../navigationTiming.js";
  import { pagePayload } from "../pageRead.svelte.js";
  import { weekNav } from "../weekNav.svelte.js";
  import Calendar from "./Calendar.svelte";
  import LoadError from "./LoadError.svelte";
  import Skeleton from "./Skeleton.svelte";

  let { refreshVersion = 0, onread = () => {} } = $props();
  const page = pagePayload({
    key: () => weekNav.start, load: loadCalendarWeek, refresh: () => refreshVersion, onread: (p) => onread(p),
  });
  const shown = $derived(!!page.data && page.key === weekNav.start);
  const plan = $derived(page.data ? mergePlanCompletions(calendarPlan(page.data, page.key), completionsFor(page.stamp)) : null);
  $effect(() => { if (shown) contentRendered("calendar", !page.loading && !page.error); });
</script>

{#if page.error}
  <LoadError what="this week" error={page.error} onretry={page.retry} retrying={page.loading} />
{/if}
{#if shown}
  <Calendar {plan} />
{:else if !page.error}
  <Skeleton kind="week" />
{/if}
