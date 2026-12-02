<script module>
  import { addDays, dayRange, localToday, mondayOf } from "../../dates.js";
  import { fmtDuration } from "../../durations.js";
  import { total, whole } from "../../units.js";

  /** The latest weeks the list shows open; the earlier ones sit under one fold. */
  export const OPEN_WEEKS = 4;

  const sum = (rows, field) => rows.reduce((n, a) => (a[field] != null ? (n ?? 0) + a[field] : n), null);

  /**
   * The rows, latest first, grouped by training week (Monday to Sunday, the plan's week), each with
   * its name ("This week", "Last week", "16–22 Nov", with the year for a past year's) and its totals:
   * time, then load ("≈" when a row's is estimated), and with one sport shown its distance between
   * them (a swim's kilometres and a ride's do not add up). A week with no activity is not listed.
   */
  export function activityWeeks(rows, today, { sport = null } = {}) {
    const thisWeek = mondayOf(today);
    const weeks = new Map();
    for (const a of rows) {
      const monday = mondayOf(a.date);
      if (!weeks.has(monday)) weeks.set(monday, []);
      weeks.get(monday).push(a);
    }
    return [...weeks].map(([monday, held]) => {
      const sunday = addDays(monday, 6);
      const name = monday === thisWeek ? "This week" : monday === addDays(thisWeek, -7) ? "Last week"
        : `${dayRange(monday, sunday)}${sunday.slice(0, 4) !== today.slice(0, 4) ? ` ${sunday.slice(0, 4)}` : ""}`;
      const km = sport ? sum(held, "distance_km") : null;
      const load = sum(held, "load_score");
      // A total with an estimate in it is an estimate, marked as its rows are.
      const rough = held.some((a) => a.load_score != null && a.estimated_load) ? "≈ " : "";
      const totals = [fmtDuration(sum(held, "duration_min")) || null, km ? total(km, "km") : null,
                      load != null ? `${rough}${whole(load)} load` : null].filter(Boolean).join(" · ");
      return { monday, name, totals, rows: held };
    });
  }
</script>

<script>
  // The full recent-activities list (route #/activities), sport-filterable, by training week: each
  // week names itself and its totals above its rows, as a training log reads (the redesign of
  // 2026-12-02: the list was one run of 120 rows). The latest weeks are open; the rest fold.
  import ActivityRow from "./ActivityRow.svelte";
  import Button from "../Button.svelte";
  import Skeleton from "../Skeleton.svelte";
  import LoadError from "../LoadError.svelte";
  import { activityStore, loadActivityIndex } from "../../activity.svelte.js";
  import { pageRead } from "../../pageRead.svelte.js";
  import { contentRendered } from "../../navigationTiming.js";
  import { count } from "../../words.js";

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
  const weeks = $derived(activityWeeks(rows, localToday(), { sport: filter === "all" ? null : filter }));
  const uid = $props.id();
  let earlierOpen = $state(false);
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
    {#each weeks.slice(0, OPEN_WEEKS) as w (w.monday)}{@render week(w)}{/each}
    {#if weeks.length > OPEN_WEEKS}
      {@const earlier = weeks.slice(OPEN_WEEKS)}
      <div class="more">
        <Button variant="secondary" full aria-expanded={earlierOpen} aria-controls="{uid}-earlier"
                onclick={() => (earlierOpen = !earlierOpen)}>
          {earlierOpen ? "Hide" : "Show"} {count(earlier.length, "earlier week")}
        </Button>
      </div>
      <div class="earlier" id="{uid}-earlier" hidden={!earlierOpen}>
        {#each earlier as w (w.monday)}{@render week(w)}{/each}
      </div>
    {/if}
  {/if}
</div>

{#snippet week(w)}
  <section class="week" aria-labelledby="{uid}-{w.monday}">
    <div class="wh">
      <h3 id="{uid}-{w.monday}">{w.name}</h3>
      {#if w.totals}<span class="tot tnum">{w.totals}</span>{/if}
    </div>
    <div class="list card">
      {#each w.rows as a (a.key)}<ActivityRow activity={a} detail />{/each}
    </div>
  </section>
{/snippet}

<style>
  /* Today's column, as its recent activities list (desktop review 2026-12-02). */
  .wrap { flex: 1; min-height: 0; overflow: auto; max-width: 640px; margin: 0 auto; width: 100%; }
  .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: var(--space-5); }
  .h { margin: 0; font: 700 20px var(--font-ui); color: var(--ink-0); }
  .filters { display: inline-flex; flex-wrap: wrap; gap: var(--space-2); }
  .f { background: none; border: 1px solid var(--border-control); color: var(--ink-2); cursor: pointer;
       font: 600 12px var(--font-ui); min-height: 44px; min-width: 44px; padding: 0 12px; border-radius: 8px; }
  .f.on { background: var(--dark-surface); color: var(--dark-fg); border-color: var(--dark-surface); }
  .f:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .empty { padding: 30px 4px; color: var(--ink-3); }
  .failed { margin-bottom: var(--space-4); }
  /* The rows' measure is the list's own (ActivityRow's `detail`): 16 px and the row's 4, so their
     text starts 20 px in, as in every card, and a week's name starts there too. Its totals end where
     the rows' figures do, before their 16 px arrow and its 12 px gap; on a phone, where the figures
     ride the date line, at the arrow's edge. The earlier weeks open under an outline button. */
  .list { display: flex; flex-direction: column; padding: 7px 16px; }
  .week + .week, .more, .earlier > .week:first-child { margin-top: var(--space-5); }
  .wh { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3);
        padding: 0 48px var(--space-2) 20px; }
  .wh h3 { margin: 0; font: 700 var(--fs-ui) var(--font-ui); color: var(--ink-0); }
  .tot { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); text-align: right; }
  @media (max-width: 560px) { .wh { padding-right: 20px; } }
</style>
