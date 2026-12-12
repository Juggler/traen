<script>
  // The rich completed-activity view: a dense, tabbed, TrainingPeaks-class read
  // of one executed activity. Fed by /api/activity/{key}, not the snapshot.
  //
  // Laid out as the Session screen is (DESIGN.md): the activity's card (its done state, sport and day,
  // title, where and how it felt, and its key figures in a row), then one sheet: how it went against
  // its session, what the athlete records after it, the recorded detail in tabs, and the run's shoe. On a
  // desktop the card stands on the left, held in view, and the sheet scrolls beside it ("Desktop").
  import { untrack } from "svelte";
  import FigureBlock from "../FigureBlock.svelte";
  import Parts from "../Parts.svelte";
  import StatusBadge from "../StatusBadge.svelte";
  import Skeleton from "../Skeleton.svelte";
  import Tabs from "../Tabs.svelte";
  import LoadError from "../LoadError.svelte";
  import ActivityOverview from "./ActivityOverview.svelte";
  import ActivityCharts from "./ActivityCharts.svelte";
  import ActivityLaps from "./ActivityLaps.svelte";
  import ActivityIntervals from "./ActivityIntervals.svelte";
  import ActivityCurve from "./ActivityCurve.svelte";
  import ActivityDynamics from "./ActivityDynamics.svelte";
  import ActivityNerd from "./ActivityNerd.svelte";
  import ActivityResult, { saysMore } from "./ActivityResult.svelte";
  import SessionReportCard from "../SessionReportCard.svelte";
  import ShoePick from "../ShoePick.svelte";
  import { activityStore, loadActivity } from "../../activity.svelte.js";
  import { loadSessionReport, sessionReports } from "../../interactions.svelte.js";
  import { fmtDate } from "../../dates.js";
  import { capitalised, SPORT_LABEL } from "../../words.js";
  import { fmtDuration, hms } from "../../durations.js";
  import { fmtNum, kmh, pace, paceUnit, tempC, whole } from "../../units.js";
  import { contentRendered } from "../../navigationTiming.js";
  import { pageRead } from "../../pageRead.svelte.js";
  import { holdInView } from "../../holdInView.js";

  let { key, refreshVersion = 0, onread = () => {} } = $props();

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
  // The date first, then the sport, in the session card's words, so the two cards of one session read alike.
  const caption = $derived(payload ? `${fmtDate(dateISO)} · ${SPORT_LABEL[payload.sport] ?? capitalised(payload.sport)}` : "");
  const title = $derived(payload?.linkage?.title || payload?.intervals?.summary || payload?.title
    || payload?.headline?.location_name || (payload ? capitalised(payload.sport) : ""));
  // Done as everywhere: the done surface and the tick over the date line (DESIGN.md, principle 3); the
  // states a word must name (partial, modified, missed) keep their badge under the title.
  const status = $derived(payload?.linkage?.status ?? null);
  const done = $derived(status === "completed");
  const h = $derived(payload?.headline ?? {});
  // Where and in what weather, as one line of parts under the title (they were chips). How it felt is the
  // record's below, the watch's answers among it, on the scales the athlete picks on.
  const meta = $derived(payload ? [
    h.location_name,
    payload.weather?.temp_c != null
      ? [tempC(payload.weather.temp_c), payload.weather.description].filter(Boolean).join(", ") : null,
  ] : []);
  // The plan's time and distance for a plan-matched activity, from its comparison: the card says them in one
  // line under its figures ("Planned 45 min, 8 km"; in a caption they pushed the row's fourth figure to a
  // line of its own), and "How it went" leaves those rows out, so the result is said once (DESIGN.md,
  // principle 4).
  const plan = $derived.by(() => {
    const of = (metric) => payload?.execution?.deltas?.find((d) => d.metric === metric && d.planned != null) ?? null;
    const dur = of("duration");
    const dist = of("distance");
    return { duration: dur ? fmtDuration(dur.planned) || dur.planned_label : null, distance: dist?.planned_label ?? null };
  });
  // The key figures, in a row: duration (the session card's word), distance, pace (speed on a ride) and heart
  // rate; an empty one drops. A swim's pace is the stored one alone (traen/analytics/swim_pace.py), as on the
  // overview and in the query: its distance over the logged minutes would put the wall rest in.
  const figures = $derived.by(() => {
    if (!payload) return [];
    const sport = payload.sport;
    const secs = h.moving_duration_s || h.duration_s;
    const speed = secs && h.distance_km != null ? (h.distance_km * 1000) / secs : null;
    const swim = sport === "swim";
    const paced = h.avg_pace ?? (speed && !swim ? pace(speed, sport).split(" ")[0] : null);
    return [
      { metric: "duration", caption: "Duration", value: h.duration_s != null ? hms(h.duration_s) : null },
      { metric: "distance", caption: "Distance", value: h.distance_km == null ? null : swim ? whole(h.distance_km * 1000) : fmtNum(h.distance_km, 2),
        unit: swim ? "m" : "km" },
      sport === "bike" ? { caption: "Avg speed", value: speed ? kmh(speed) : null, unit: "km/h" }
        : { caption: "Avg pace", value: paced, unit: paceUnit(sport) },
      { caption: "Avg HR", value: h.avg_hr ?? null, unit: "bpm" },
    ].filter((f) => f.value != null && f.value !== "—");
  });
  // The metrics the card states with their plan, which "How it went" then leaves out.
  const stated = $derived(figures.filter((f) => plan[f.metric]).map((f) => f.metric));
  const plannedLine = $derived(stated.length ? `Planned ${stated.map((m) => plan[m]).join(", ")}` : null);

  const tabs = $derived.by(() => {
    if (!payload) return [];
    const t = [{ id: "overview", label: "Overview" }];
    if (payload.streams) t.push({ id: "charts", label: "Charts" });
    if (payload.laps?.length) t.push({ id: "laps", label: "Laps" });
    if (payload.intervals?.detected || payload.execution?.bouts?.length)
      t.push({ id: "intervals", label: "Intervals" });
    if (payload.peaks?.length) t.push({ id: "curve", label: "Curve" });
    if (payload.dynamics) t.push({ id: "dynamics", label: "Dynamics" });
    t.push({ id: "nerd", label: "Raw" });
    return t;
  });

  let tab = $state("overview");
  // Keep the active tab valid as payloads change (fall back to Overview).
  const activeTab = $derived(tabs.some((t) => t.id === tab) ? tab : "overview");
</script>

<div class="wrap">
  {#if err && !payload}
    <LoadError what="this activity" error={err} onretry={page.retry} retrying={reading} />
  {:else if !payload}
    <Skeleton />
  {:else}
    <div class="cols">
      <div class="held" {@attach holdInView}>
        <article class="card head" class:done aria-labelledby="activity-title">
          {#if done}<p class="state"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 8.4 7 10.8l4.5-5.6" /></svg>Done</p>{/if}
          <p class="cap">{caption}</p>
          <h2 class="title" id="activity-title">{title}</h2>
          {#if status && !done}<div class="badge"><StatusBadge {status} /></div>{/if}
          {#if meta.some(Boolean)}<p class="meta"><Parts parts={meta} /></p>{/if}
          {#if figures.length}
            <div class="figs">
              {#each figures as f (f.caption)}<FigureBlock value={f.value} unit={f.unit} caption={f.caption} size="normal" />{/each}
            </div>
            {#if plannedLine}<p class="planned">{plannedLine}</p>{/if}
          {/if}
        </article>
      </div>

      <!-- The activity's sections, one sheet under its card (DESIGN.md, principle 1). -->
      <div class="sheet">
        {#if saysMore(payload.execution, stated)}
          <section class="sec" aria-labelledby="activity-result">
            <ActivityResult execution={payload.execution} sport={payload.sport} {stated} labelledby="activity-result" />
          </section>
        {/if}

        <!-- Keyed for the same reason as on the session detail: this component is
             reused across hash navigations, and its draft is per-activity. -->
        <section class="sec">
          {#key key}
            <SessionReportCard
              activityKey={key}
              durationMinutes={payload.duration_minutes ?? 0}
              plannedFuelling={payload.execution?.fuelling?.prescribed ?? null}
              compact
            />
          {/key}
        </section>

        <section class="sec data" aria-label="Recorded data">
          <Tabs {tabs} active={activeTab} onselect={(id) => (tab = id)} label="Activity sections" />

          <div class="page">
            {#if activeTab === "overview"}<ActivityOverview {payload} />
            {:else if activeTab === "charts"}<ActivityCharts {payload} />
            {:else if activeTab === "laps"}<ActivityLaps {payload} />
            {:else if activeTab === "intervals"}<ActivityIntervals {payload} />
            {:else if activeTab === "curve"}<ActivityCurve {payload} />
            {:else if activeTab === "dynamics"}<ActivityDynamics {payload} />
            {:else if activeTab === "nerd"}<ActivityNerd {payload} />{/if}
          </div>
        </section>

        {#if payload.shoe}
          <!-- A run's shoe and where it came from (WP45), last, as the Session screen's kit; no other
               sport has a shoe line. -->
          <section class="sec" aria-labelledby="activity-kit">
            <h2 class="h" id="activity-kit">Kit</h2>
            <ShoePick kind="activity" id={payload.shoe.activity_key} view={payload.shoe} />
          </section>
        {/if}
      </div>
    </div>
  {/if}
</div>

<style>
  /* The Session screen's column, the shell's (`--column`, desk.js: 640 px up to a desktop's): the activity's
     card, its answers and its tables read at the width the session does (at 1080 px each effort answer was
     180 px wide; desktop review 2026-12-02). The columns below key on this width, not the window's. */
  .wrap { flex: 1; min-height: 0; overflow: auto; max-width: var(--column, 640px); margin: 0 auto; width: 100%;
          display: flex; flex-direction: column; gap: var(--space-4); padding-bottom: var(--space-7);
          container-type: inline-size; }
  .cols { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  /* A desktop's two columns, as the session's (DESIGN.md, "Desktop"): what it was, held in view while it
     fits (holdInView.js), and its sheet scrolling beside it, both from the top. */
  @container (min-width: 880px) {
    .cols { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: var(--space-5); align-items: start; }
    .held:global([data-held]) { position: sticky; top: 0; }
  }
  /* The activity's card: as the session's, without a photo. */
  .head { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-5); }
  .head.done { background: var(--done-surface); }
  .state { margin: 0; display: flex; align-items: center; gap: var(--space-1); font: 700 var(--fs-meta)/1.4 var(--font-ui);
           color: var(--done-ink); }
  .state svg { width: 16px; height: 16px; flex: 0 0 auto; border-radius: 50%; background: var(--done); fill: none;
               stroke: var(--surface); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .state + .cap { margin-top: calc(-1 * var(--space-1)); }
  .cap { margin: 0; }
  .title { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
           letter-spacing: -0.005em; word-spacing: var(--display-word-space); color: var(--ink-0);
           text-wrap: pretty; overflow-wrap: anywhere; }
  .meta { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .planned { margin: var(--space-2) 0 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .figs { display: flex; flex-wrap: wrap; column-gap: var(--space-4); row-gap: var(--space-3); margin-top: var(--space-2); }

  .sec { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5) var(--space-5); min-width: 0; }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .data > :global(.tabs) { margin-top: calc(-1 * var(--space-2)); }
  .page { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
</style>
