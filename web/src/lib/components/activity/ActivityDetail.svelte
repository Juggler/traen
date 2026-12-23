<script>
  // An activity with no planned session behind it, fed by /api/activity/{key}: the done session's screen
  // without a plan (SessionDetail), from the same parts. Its card says what was done, "How it went" draws
  // it, what the athlete adds follows (the only place a synced activity with no session has for it), then
  // every other figure and the run's shoe. An activity that completed a planned session is that session's
  // screen, so its address leads there (`onplanned`). It was a screen of seven tabs behind the session's.
  import { untrack } from "svelte";
  import DetailColumns from "../DetailColumns.svelte";
  import FigureBlock from "../FigureBlock.svelte";
  import LoadError from "../LoadError.svelte";
  import Recording, { recordingShows } from "./Recording.svelte";
  import RecordingMore from "./RecordingMore.svelte";
  import SessionHero from "../SessionHero.svelte";
  import SessionReportCard from "../SessionReportCard.svelte";
  import ShoePick from "../ShoePick.svelte";
  import Skeleton from "../Skeleton.svelte";
  import { activityStore, loadActivity } from "../../activity.svelte.js";
  import { loadSessionReport, sessionReports } from "../../interactions.svelte.js";
  import { capitalised, SPORT_LABEL } from "../../words.js";
  import { contentRendered } from "../../navigationTiming.js";
  import { pageRead } from "../../pageRead.svelte.js";
  import { photoFor } from "../../photos.js";
  import { doneFigures, doneWhen, doneWhere } from "../../recordingView.js";

  let { key, refreshVersion = 0, onread = () => {}, onplanned = () => {} } = $props();
  const uid = $props.id();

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
        const landed = await loadActivity(k, current);
        if (current()) failure = landed ? null : { key: k, error: activityStore.error };
        // Only on what the server says now: the held copy may name a session the activity has left since.
        if (landed?.session_id) onplanned(landed.session_id);
        return Boolean(landed);
      } finally {
        if (mine === reads) reading = false;
      }
    },
  });

  const read = $derived(activityStore.byKey[key] ?? null);
  // Drawn only without a session: the read leads to the session's screen otherwise.
  const recording = $derived(read && !read.session_id ? read : null);
  // Untracked for the same reason as on the session detail: the loader's
  // synchronous prefix reads and then writes `sessionReports.errors`, which
  // under this effect's tracking is a self-invalidating loop. A refresh moves the epoch: re-read.
  $effect(() => { void sessionReports.epoch; if (recording) untrack(() => loadSessionReport(key)); });

  const err = $derived(failure?.key === key ? failure.error : null);
  $effect(() => { if (recording) contentRendered("activity", !activityStore.loading && !err); });

  // The day is the athlete's, as the payload dates it: slicing `started_at` read the UTC date, the day
  // before for a session after local midnight (BH-61).
  const eyebrow = $derived(recording ? [doneWhen(recording), SPORT_LABEL[recording.sport] ?? capitalised(recording.sport)] : []);
  const title = $derived(recording ? recording.interval_summary || recording.title || recording.headline?.location_name
                                     || capitalised(recording.sport) : "");
  const photo = $derived(recording ? photoFor({ key, sport: recording.sport, shape: "tall", month: Number(recording.date.slice(5, 7)) }) : null);
  const figures = $derived(doneFigures(recording));
</script>

{#snippet heroFigures()}
  {#each figures as f (f.caption)}<FigureBlock value={f.value} unit={f.unit} caption={f.caption} size="normal" />{/each}
{/snippet}

{#snippet card()}
  <SessionHero session={{ id: key, title }} {photo} {eyebrow} details={doneWhere(recording)} figures={heroFigures} done recorded />
{/snippet}

{#snippet main()}
  {#if recordingShows(recording)}
    <section class="card" aria-labelledby="{uid}-result">
      <h2 class="h" id="{uid}-result">How it went</h2>
      <Recording {recording} />
    </section>
  {/if}
{/snippet}

{#snippet own()}
  <!-- Keyed for the same reason as on the session detail: this component is
       reused across hash navigations, and its draft is per-activity. -->
  {#key key}
    <section class="card"><SessionReportCard activityKey={key} sport={recording.sport} durationMinutes={recording.duration_min} /></section>
  {/key}
{/snippet}

{#snippet more()}
  <RecordingMore {recording} />
  {#if recording.shoe}
    <!-- A run's shoe and where it came from (WP45), last, as the Session screen's kit; no other
         sport has a shoe line. -->
    <section class="card" aria-labelledby="{uid}-kit">
      <h2 class="h" id="{uid}-kit">Kit</h2>
      <ShoePick kind="activity" id={recording.shoe.activity_key} view={recording.shoe} />
    </section>
  {/if}
{/snippet}

<div class="detail">
  {#if err && !recording}
    <LoadError what="this activity" error={err} onretry={page.retry} retrying={reading} />
  {:else if !recording}
    <Skeleton />
  {:else}
    <DetailColumns spread bare={!recordingShows(recording)} {card} {main} {own} {more} />
  {/if}
</div>

<style>
  /* The Session screen's column, the shell's (`--column`, desk.js). The columns (DetailColumns) key on this
     width, not the window's. */
  .detail { width: 100%; max-width: var(--column, 640px); margin: 0 auto; min-width: 0; overflow-x: clip;
            container-type: inline-size; }
  .card { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5) var(--space-5); }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
</style>
