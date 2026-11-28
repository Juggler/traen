<script>
  // The Plan screen's read (`/api/plan`): loaded when the screen opens and again on a refresh, as the
  // Calendar loads its week. What it draws is Plan.svelte's; the check-ins that wait on the athlete
  // come from the app's own check-in read, never this page (trap 6).
  import { auth } from "../auth.svelte.js";
  import { inbox } from "../inbox.svelte.js";
  import { contentRendered } from "../navigationTiming.js";
  import { pagePayload } from "../pageRead.svelte.js";
  import { loadPlan } from "../pages.js";
  import { setPlanTab } from "../planTab.svelte.js";
  import LoadError from "./LoadError.svelte";
  import Plan from "./Plan.svelte";
  import Skeleton from "./Skeleton.svelte";

  let { refreshVersion = 0, onread = () => {}, ontoday = () => {}, onweek = () => {} } = $props();
  const page = pagePayload({
    load: (_, signal) => loadPlan(signal), refresh: () => refreshVersion, onread: (p) => onread(p),
    onData: (payload) => setPlanTab(payload.has_plan, auth.email),
  });

  const waiting = $derived((inbox.items ?? []).filter((i) => !i.answered).length);
  $effect(() => { if (page.data) contentRendered("plan", !page.loading && !page.error); });
</script>

{#if page.error}
  <LoadError what="your plan" error={page.error} onretry={page.retry} retrying={page.loading} />
{/if}
{#if page.data}
  <Plan plan={page.data} {waiting} {ontoday} {onweek} />
{:else if !page.error}
  <Skeleton />
{/if}
