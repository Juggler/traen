<script>
  // Today's one question about a hard run or ride (D313): how hard its hardest part was, with the same answers as on
  // the session's own page (HardestPart), saved to the same record. The server picks the session (`/api/effort-ask`,
  // read once Today is drawn and on each refresh; a read that fails asks nothing). The card leaves once it is
  // answered: here at the next visit or the next day, so nothing folds away under the thumb and the questions under
  // the first can follow; elsewhere (its own page, their Claude) as soon as the record says so.
  import HardestPart from "./HardestPart.svelte";
  import { DOW_LONG, addDays, dayNumber, mondayOf } from "../dates.js";
  import { saveSessionReport, sessionReports } from "../interactions.svelte.js";
  import { pagePayload } from "../pageRead.svelte.js";
  import { loadEffortAsk } from "../pages.js";
  import { createReportSaveQueue, hardestPartLine, hardestPartPayload } from "../sessionReport.js";

  let { today, refreshVersion = 0 } = $props();
  const page = pagePayload({ load: (_, signal) => loadEffortAsk(signal), refresh: () => refreshVersion });
  const ask = $derived(page.data?.ask ?? null);

  // The session answered on this visit, held while the card stands: a fresh read no longer names it.
  let held = $state(null);
  const elsewhere = $derived(!held && ask && hardestPartLine(sessionReports.byKey[ask.activity_key] ?? {}) !== "");
  const shown = $derived(held ?? (elsewhere ? null : ask));
  const when = (day) => (day === today ? "today’s" : day === addDays(today, -1) ? "yesterday’s"
    : `${DOW_LONG[dayNumber(day) - dayNumber(mondayOf(day))]}’s`);
  const why = (a) => (a.percent > 100 ? `was ${a.percent - 100}% over your estimate that morning`
    : `came to ${a.percent}% of your estimate that morning`);

  let draft = $state({ effort_label: "", fresh: "", minutes_in_reserve: "" });
  let saveState = $state("idle");
  let queue = null;
  // What was answered here, the only part that goes out: the record may hold an answer their Claude took since the
  // question was read. "All out" leaves no minutes, so it says so.
  let touched = new Set();
  function edited() {
    held ??= ask;
    for (const [name, value] of Object.entries(draft)) if (value !== "") touched.add(name);
    if (draft.effort_label === "all_out") touched.add("minutes_in_reserve");
    queue ??= createReportSaveQueue({
      key: held.activity_key, put: saveSessionReport, onState: (state) => { saveState = state; },
      read: () => Object.fromEntries(Object.entries(hardestPartPayload(draft)).filter(([name]) => touched.has(name))),
    });
    queue.queue();
  }
  // Today can stay open for days: a new one lets the answered session go, and the next question in.
  $effect(() => {
    void today;
    return () => {
      void queue?.destroy();
      queue = held = null;
      touched = new Set();
      draft = { effort_label: "", fresh: "", minutes_in_reserve: "" };
      saveState = "idle";
    };
  });
</script>

{#if shown}
  <article class="card" data-effort-ask={shown.activity_key}>
    <div class="head">
      <span class="kicker">For your {shown.sport === "run" ? "pace" : "power"} curve</span>
      <span class="save" class:err={saveState === "error"} role="status">
        {saveState === "saving" ? "Saving…" : saveState === "saved" ? "Saved" : saveState === "error" ? "Couldn’t save" : ""}
      </span>
      {#if saveState === "error"}<button type="button" class="retry" onclick={() => queue.queue()}>Try again</button>{/if}
    </div>
    <h2 class="title">How hard was {when(shown.date)} {shown.sport === "run" ? "run" : "ride"}?</h2>
    <p class="body">Its best {shown.effort} {why(shown)}. Only you know if there was more.</p>
    <div class="answers">
      <HardestPart bind:label={draft.effort_label} bind:fresh={draft.fresh} bind:reserve={draft.minutes_in_reserve}
                   onedit={edited} asked />
    </div>
  </article>
{/if}

<style>
  /* A check-in's card (Inbox), with the record's answers in it. */
  .card { padding: var(--space-4) var(--space-5) var(--space-5); }
  .head { display: flex; align-items: center; gap: var(--space-2); margin-bottom: var(--space-2); }
  .kicker, .save { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .save { margin-left: auto; font-weight: 500; }
  .save.err { color: var(--warn); }
  .retry { min-height: 44px; margin: calc(-1 * var(--space-3)) 0; background: none; border: 0; padding: 0 var(--space-1);
           cursor: pointer; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline;
           text-underline-offset: 3px; }
  .retry:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .title { margin: 0 0 var(--space-1); font: 700 var(--fs-lead)/1.3 var(--font-ui); color: var(--ink-0); }
  .body { margin: 0 0 var(--space-3); font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
  .answers { display: flex; flex-direction: column; gap: var(--space-3); }
</style>
