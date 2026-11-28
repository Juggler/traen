<script>
  // The rich completed-activity view: a dense, tabbed, TrainingPeaks-class read
  // of one executed activity. Fed by /api/activity/{key}, not the snapshot.
  import { untrack } from "svelte";
  import SportGlyph from "../SportGlyph.svelte";
  import StatusBadge from "../StatusBadge.svelte";
  import Skeleton from "../Skeleton.svelte";
  import LoadError from "../LoadError.svelte";
  import ActivityOverview from "./ActivityOverview.svelte";
  import ActivityCharts from "./ActivityCharts.svelte";
  import ActivityLaps from "./ActivityLaps.svelte";
  import ActivityIntervals from "./ActivityIntervals.svelte";
  import ActivityCurve from "./ActivityCurve.svelte";
  import ActivityDynamics from "./ActivityDynamics.svelte";
  import ActivityNerd from "./ActivityNerd.svelte";
  import SessionReportCard from "../SessionReportCard.svelte";
  import ShoePick from "../ShoePick.svelte";
  import { activityStore, loadActivity } from "../../activity.svelte.js";
  import { loadSessionReport, sessionReports } from "../../interactions.svelte.js";
  import { fmtDate } from "../../dates.js";
  import { capitalised } from "../../words.js";
  import { borg, tempC } from "../../units.js";
  import { contentRendered } from "../../navigationTiming.js";
  import { pageRead } from "../../pageRead.svelte.js";

  let { key, onback, refreshVersion = 0, onread = () => {} } = $props();

  // Every open re-reads — the store's one rule (activity.svelte.js): the
  // payload changes behind this page's back (an answer given on the inbox, a later sync), so a
  // held copy is what paints first, never what is current. A failed read offers "Try again". The
  // store clears its error as a read starts, so the page holds this key's failure itself: the card
  // stays while Try again reads, saying so, and goes once a read lands.
  let failure = $state(null); // { key, error } of the last read that failed
  let reading = $state(false);
  let reads = 0; // the latest read's number: only it ends `reading`, whether or not it is still current
  const page = pageRead({
    key: () => key, refresh: () => refreshVersion, onread: (p) => onread(p),
    read: async (k, { current }) => {
      if (!k) return false;
      const mine = ++reads;
      reading = true;
      try {
        const ok = Boolean(await loadActivity(k, current));
        if (current()) failure = ok ? null : { key: k, error: activityStore.error };
        return ok;
      } finally {
        if (mine === reads) reading = false;
      }
    },
  });
  // The post-session record. This is the ONLY surface for a device-synced
  // activity with no plan session behind it — and a synced session had no
  // durable place for the athlete's own RPE at all before it.
  //
  // Untracked for the same reason as on the session detail: the loader's
  // synchronous prefix reads and then writes `sessionReports.errors`, which
  // under this effect's tracking is a self-invalidating loop. A refresh moves the epoch: re-read.
  $effect(() => { void sessionReports.epoch; if (key) untrack(() => loadSessionReport(key)); });
  // Reset to Overview when the activity changes (the component is reused across
  // hash navigations, so tab state would otherwise carry over between activities).
  $effect(() => { void key; tab = "overview"; });

  const payload = $derived(activityStore.byKey[key] ?? null);
  const err = $derived(failure?.key === key ? failure.error : null);
  $effect(() => { if (payload) contentRendered("activity", !activityStore.loading && !err); });

  // The athlete's day, as the payload dates it: slicing `started_at` read the UTC date,
  // the day before for a session after local midnight (BH-61).
  const dateISO = $derived(payload ? payload.date : null);
  const caption = $derived(payload ? `${capitalised(payload.sport)} · ${fmtDate(dateISO)}` : "");
  const title = $derived(payload?.linkage?.title || payload?.intervals?.summary || payload?.title
    || payload?.headline?.location_name || (payload ? capitalised(payload.sport) : ""));

  const tabs = $derived.by(() => {
    if (!payload) return [];
    const t = [{ id: "overview", label: "Overview" }];
    if (payload.streams) t.push({ id: "charts", label: "Charts" });
    if (payload.laps?.length) t.push({ id: "laps", label: "Laps" });
    if (payload.intervals?.detected || payload.execution?.bouts?.length)
      t.push({ id: "intervals", label: "Intervals" });
    if (payload.peaks?.length) t.push({ id: "curve", label: "Curve" });
    if (payload.dynamics) t.push({ id: "dynamics", label: "Dynamics" });
    t.push({ id: "nerd", label: "Nerd" });
    return t;
  });

  let tab = $state("overview");
  // Keep the active tab valid as payloads change (fall back to Overview).
  const activeTab = $derived(tabs.some((t) => t.id === tab) ? tab : "overview");
</script>

<div class="wrap">
  <button class="back" onclick={() => onback?.()}>← Back</button>

  {#if err && !payload}
    <LoadError what="this activity" error={err} onretry={page.retry} retrying={reading} />
  {:else if !payload}
    <Skeleton />
  {:else}
    <header class="head">
      <SportGlyph sport={payload.sport} size={46} />
      <div class="htext">
        <div class="caprow">
          <span class="cap">{caption}</span>
          {#if payload.linkage?.status}<StatusBadge status={payload.linkage.status} />{/if}
          {#if payload.estimated_load}<span class="est">Estimated</span>{/if}
        </div>
        <h2 class="title">{title}</h2>
        <div class="meta">
          {#if payload.headline?.location_name}<span class="mchip">{payload.headline.location_name}</span>{/if}
          {#if payload.weather?.temp_c != null}
            <span class="mchip">{tempC(payload.weather.temp_c)}{#if payload.weather.description}, {payload.weather.description}{/if}</span>
          {/if}
          {#if payload.headline?.feel != null}<span class="mchip">Feel {payload.headline.feel}<small>/100</small></span>{/if}
          {#if payload.headline?.workout_rpe != null}<span class="mchip">RPE {borg(payload.headline.workout_rpe)}</span>{/if}
        </div>
      </div>
    </header>

    {#if payload.shoe}
      <!-- A run's shoe and where it came from (WP45); no other sport has a shoe line. -->
      <section class="shoecard" aria-label="The run's shoe">
        <ShoePick kind="activity" id={payload.shoe.activity_key} view={payload.shoe} />
      </section>
    {/if}

    <!-- Keyed for the same reason as on the session detail: this component is
         reused across hash navigations, and its draft is per-activity. -->
    {#key key}
      <SessionReportCard
        activityKey={key}
        durationMinutes={payload.duration_minutes ?? 0}
        plannedFuelling={payload.execution?.fuelling?.prescribed ?? null}
        compact
      />
    {/key}

    <nav class="tabs" aria-label="Activity sections">
      {#each tabs as t (t.id)}
        <button class="tab" class:on={activeTab === t.id} aria-current={activeTab === t.id ? "true" : undefined}
                onclick={() => (tab = t.id)}>{t.label}</button>
      {/each}
    </nav>

    <section class="page">
      {#if activeTab === "overview"}<ActivityOverview {payload} />
      {:else if activeTab === "charts"}<ActivityCharts {payload} />
      {:else if activeTab === "laps"}<ActivityLaps {payload} />
      {:else if activeTab === "intervals"}<ActivityIntervals {payload} />
      {:else if activeTab === "curve"}<ActivityCurve {payload} />
      {:else if activeTab === "dynamics"}<ActivityDynamics {payload} />
      {:else if activeTab === "nerd"}<ActivityNerd {payload} />{/if}
    </section>
  {/if}
</div>

<style>
  .wrap { flex: 1; min-height: 0; overflow: auto; max-width: 1080px; margin: 0 auto; width: 100%; }
  .back { display: inline-flex; align-items: center; min-height: 44px; background: none; border: none;
          color: var(--ink-2); font: 600 12px var(--font-ui); cursor: pointer; padding: 0 var(--space-2) 0 0; }
  .back:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .shoecard { background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card);
              padding: var(--space-4); margin-bottom: var(--space-4); }
  .head { display: flex; gap: 14px; align-items: flex-start; padding-bottom: 14px; }
  .htext { min-width: 0; flex: 1; }
  .caprow { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
  .est { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--warn); background: var(--warn-soft);
         border-radius: var(--r-chip); padding: 2px var(--space-2); }
  .title { margin: 6px 0 0; font: 700 22px var(--font-ui); letter-spacing: -0.015em; color: var(--ink-0); line-height: 1.15; }
  .meta { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
  .mchip { font: 500 12px var(--font-ui); color: var(--ink-2); background: var(--surface-2);
           border: 1px solid var(--border-1); border-radius: 6px; padding: 3px 9px; }
  .mchip small { color: var(--ink-3); }
  .tabs { display: flex; gap: 2px; overflow-x: auto; border-bottom: 1px solid var(--divider);
          margin: 16px 0; scrollbar-width: none; }
  .tabs::-webkit-scrollbar { display: none; }
  .tab { flex: 0 0 auto; min-height: 44px; background: none; border: none; cursor: pointer; padding: 9px 12px;
         font: 600 12.5px var(--font-ui); color: var(--ink-2); border-bottom: 2px solid transparent; margin-bottom: -1px; }
  .tab:hover { color: var(--ink-1); }
  .tab.on { color: var(--ink-0); font-weight: 700; border-bottom-color: var(--accent); }
  .tab:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .page { display: flex; flex-direction: column; gap: 16px; min-width: 0; padding-bottom: 40px; }
</style>
