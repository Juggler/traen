<script>
  // The post-session record (gap 9/12/15) — the SAME three fields the strength
  // tail collects (ReportFields, the one copy of both), on every sport and on every activity.
  //
  // The adoption argument is that this asks the athlete for nothing new: same
  // scales, same widgets, same autosave, on a surface they already open. It
  // spends no asking budget because it never enters a queue — it is the same
  // affordance as the comment box, not an inbox item.
  //
  // Fuelling is CONDITIONAL and collapsed: offered past the 60-minute boundary
  // the server takes from FUELLING_BANDS (below it the band is "not fuelling
  // determined"), OR when the planned session prescribes a structured fuelling
  // dose (gap 12 — gap 9 §2.7's second trigger arm, inert until that landed).
  // Collapsed costs one tap and no attention.
  //
  // A run or a ride also takes an answer about its hardest part (HardestPart, D308), collapsed the same way.
  import { onDestroy, untrack } from "svelte";
  import HardestPart from "./HardestPart.svelte";
  import ReportFields from "./ReportFields.svelte";
  import {
    createReportSaveQueue,
    emptyReportDraft,
    fuellingOffered as fuellingOfferedFor,
    fuellingPlanLabel,
    hardestPartLine,
    hardestPartOffered,
    hydrateReportDraft,
    reportIsEditable,
    reportLoadState,
    reportPayload,
    shouldHydrate,
  } from "../sessionReport.js";
  import {
    retrySessionReport,
    saveSessionReport,
    sessionReports,
  } from "../interactions.svelte.js";

  let { activityKey, sport, durationMinutes = 0, plannedFuelling = null } = $props();

  // The activity this INSTANCE belongs to, captured once at construction.
  //
  // Both parents wrap this in `{#key activityKey}` so navigating A -> B builds a
  // fresh component rather than reusing one whose `hydrated`, `draft` and queue
  // revisions were initialised for A. This capture is the second half of that
  // fix and guards a case `{#key}` alone does not: `queue.destroy()` DRAINS a
  // pending save, so a 650 ms autosave in flight while the key changes would
  // otherwise resolve `activityKey` to B and write A's fields onto B.
  // svelte-ignore state_referenced_locally
  const ownKey = activityKey;

  // No `??` on this line, deliberately: `reportLoadState` needs `undefined` (not
  // fetched) and `null` (fetched, none exists) to stay distinct, and says why.
  const stored = $derived(sessionReports.byKey[ownKey]);
  // The watch's answers, from the same read, for ReportFields to show (D213).
  const watch = $derived(sessionReports.watch[ownKey] ?? null);
  const loadState = $derived(reportLoadState(stored, sessionReports.errors[ownKey]));
  // Both unsettled states lock the form. A failed load is terminal, so it also
  // offers the retry — nothing re-requests on its own.
  const editable = $derived(reportIsEditable(loadState));
  // The trigger lives in sessionReport.js beside the payload builder — the
  // 60-minute arm mirrors FUELLING_BANDS only to decide whether to RENDER, and
  // the prescription arm fires whenever the planned session declares a dose.
  // The server owns the numbers and the band; nothing is scored client-side.
  const fuellingOffered = $derived(fuellingOfferedFor(durationMinutes, plannedFuelling));

  let draft = $state(emptyReportDraft());
  let hydrated = $state(false);
  let fuellingOpen = $state(false);
  let saveState = $state("idle");

  // Hydrate from each record the store receives (one the athlete's Claude wrote lands on a
  // refresh) until the athlete edits. From then on the draft is theirs: re-hydrating would
  // overwrite an input they are mid-way through typing, between autosaves.
  let touched = false;
  // Whether effort and feel were both answered, by the athlete or the watch, before anything was picked
  // here: then they read as a line. Answers given on this visit keep their buttons, never folding away
  // under the thumb.
  let settled = $state(false);
  let hardestSettled = $state(false);
  $effect(() => {
    if (!shouldHydrate(loadState, touched)) return;
    const record = stored;
    const answers = watch;
    untrack(() => {
      if (hydrateReportDraft(draft, record)) fuellingOpen = true;
      settled = (record?.session_rpe ?? answers?.session_rpe) != null && (record?.feel ?? answers?.feel) != null;
      hardestSettled = hardestPartLine(draft) !== "";
      hydrated = true;
    });
  });

  // What the next save sends beside the ratings, read at the edit and never at the save: a save drained
  // after the athlete left reads props that belong to the next page, or to no session at all.
  let sends = { fuellingOffered: false, hardestEdited: false };

  const queue = createReportSaveQueue({
    key: ownKey,
    read: () => reportPayload(draft, sends),
    put: saveSessionReport,
    onState: (state) => { saveState = state; },
  });

  // Never queue a save before the stored record has landed: the draft is still
  // blank, and every field would go out as an explicit null.
  function edited(hardest = false) {
    if (!hydrated) return;
    touched = true;
    sends = { fuellingOffered, hardestEdited: sends.hardestEdited || hardest };
    queue.queue();
  }

  const saveLabel = $derived(
    loadState === "loading" ? "Loading…"
    : loadState === "error" ? "Couldn't load"
    : saveState === "saving" ? "Saving…"
    : saveState === "error" ? "Couldn't save"
    : saveState === "saved" || stored ? "Saved"
    : "Autosaves",
  );
  const failed = $derived(loadState === "error" || saveState === "error");

  onDestroy(() => { void queue.destroy(); });
</script>

<section class="report">
  <div class="head">
    <h2 class="eyebrow">After the session</h2>
    <span class="save" class:err={failed}>{saveLabel}</span>
    {#if loadState === "error"}
      <button class="retry" onclick={() => retrySessionReport(ownKey)}>Try again</button>
    {/if}
  </div>

  <ReportFields bind:effort={draft.session_rpe} bind:feel={draft.feel} bind:notes={draft.notes} onedit={() => edited()}
                watchEffort={watch?.session_rpe ?? null} watchFeel={watch?.feel ?? null} {settled} disabled={!editable} />

  {#if hardestPartOffered(sport)}
    <HardestPart bind:label={draft.effort_label} bind:fresh={draft.fresh} bind:reserve={draft.minutes_in_reserve}
                 onedit={() => edited(true)} settled={hardestSettled} disabled={!editable} />
  {/if}

  {#if fuellingOffered}
    {#if !fuellingOpen}
      <button class="disclose" disabled={!editable} aria-expanded="false" onclick={() => (fuellingOpen = true)}>Add what you ate and drank, and any stomach trouble</button>
    {:else}
      <div class="fuel">
        {#if plannedFuelling}
          <!-- The prescribed dose, as CONTEXT beside the totals the athlete
               records. Rates vs totals, deliberately unreconciled: nothing is
               scored client-side, and the athlete's Claude reads both sides upstream. -->
          <p class="hint">Prescribed: {fuellingPlanLabel(plannedFuelling)}{plannedFuelling.notes ? `. ${plannedFuelling.notes}` : ""}</p>
        {/if}
        <div class="grid three">
          <label><span>Carbs</span><input type="number" min="0" inputmode="numeric" disabled={!editable}
            bind:value={draft.carbs_g} oninput={() => edited()} /><small>g</small></label>
          <label><span>Fluid</span><input type="number" min="0" inputmode="numeric" disabled={!editable}
            bind:value={draft.fluid_ml} oninput={() => edited()} /><small>ml</small></label>
          <label><span>Sodium</span><input type="number" min="0" inputmode="numeric" disabled={!editable}
            bind:value={draft.sodium_mg} oninput={() => edited()} /><small>mg</small></label>
        </div>
        <div class="grid">
          <label><span>Stomach trouble</span><input type="number" min="0" max="10" inputmode="numeric" disabled={!editable}
            placeholder="0–10" bind:value={draft.gi_severity} oninput={() => edited()} /></label>
          <label class="wide"><span>What happened</span><input type="text" disabled={!editable}
            bind:value={draft.gi_note} oninput={() => edited()} /></label>
        </div>
        <!-- No target, no verdict. The consensus planning band lives on the
             server and is reported as context; nothing here scores an intake. -->
        <p class="hint">Totals for the session. Nothing here is scored against a target.</p>
      </div>
    {/if}
  {/if}
</section>

<style>
  /* m003 TASK-011: the record on the redesigned Session and Activity screens. Sentence-case labels,
     44 px fields in the control colour, and every colour a token (this card once named --rule,
     --surface-0 and --surface-1, which exist nowhere, and rendered as bare text on the page). */
  .report { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .head { display: flex; align-items: baseline; gap: var(--space-2); flex-wrap: wrap; }
  .eyebrow { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .save { margin-left: auto; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .save.err { color: var(--warn); }
  .retry { min-height: 44px; background: none; border: 0; padding: 0 var(--space-1); cursor: pointer;
           font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .grid { display: flex; flex-wrap: wrap; gap: var(--space-3); }
  .grid.three label { flex: 1 1 88px; }
  label { display: flex; flex-direction: column; gap: var(--space-1); flex: 1 1 120px; min-width: 0; }
  label.wide { flex: 2 1 180px; }
  label > span { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  input { font: 400 var(--fs-body) var(--font-ui); padding: 0 var(--space-3); min-height: 44px;
          border: 1px solid var(--border-control); border-radius: var(--r-input);
          background: var(--surface); color: var(--ink-0); }
  input::placeholder { color: var(--ink-2); }
  input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  input:disabled { background: var(--surface-2); color: var(--ink-2); border-style: dashed; }
  small { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .disclose { align-self: flex-start; min-height: 44px; background: none; border: 0; padding: 0 var(--space-1); cursor: pointer;
              font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px;
              text-decoration-thickness: 1px; }
  .disclose:disabled { color: var(--ink-3); cursor: default; }
  .disclose:focus-visible, .retry:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .fuel { display: flex; flex-direction: column; gap: var(--space-3); }
  .hint { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
</style>
