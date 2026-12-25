<script>
  // The exercise list IS the page; the open exercise is the cursor.
  //
  // At rest every exercise is one row: title, dose, and a dot per planned set.
  // Opening one reveals its sets as single 44px lines; confirming the last set
  // collapses it and opens the next unlogged exercise. A sticky bar carries the
  // session counter and the bulk action, so "where am I" never requires a scroll.
  //
  // `locked`: the watch recorded the session (`completionLocked`), so nothing is logged here. The log
  // is then the plan to read, headed "Planned" as How it went heads its column: each exercise one flat
  // row, its dose, rest and cue in view, with no counter, no dot per set, no tick, no Skip and nothing
  // to open. Those read "0 / 8 sets" and greyed controls under a done session (the design audit of
  // 2026-12-03), and a sentence saying so explained the system (its critic). What a set already
  // holds still shows (its dots, the top set).
  import { onDestroy, untrack } from "svelte";
  import ReportFields from "./ReportFields.svelte";
  import Scale from "./Scale.svelte";
  import SetDots from "./SetDots.svelte";
  import StrengthProgression from "./StrengthProgression.svelte";
  import {
    REPS_LEFT,
    adoptRestoredSets,
    confirmRound,
    createStrengthSaveQueue,
    createStrengthDraft,
    currentRound,
    editExact,
    exerciseKey,
    exerciseState,
    liveOutcome,
    markAllAsPrescribed,
    markStrengthDraftSaved,
    nextPendingExercise,
    repsLeftOf,
    repsLeftRow,
    roundGroup,
    rowsForExercise,
    serializeStrengthDraft,
    setAsPrescribed,
    strengthDraftIssues,
    strengthLoadLabel,
    strengthProgress,
    strengthTargetLabel,
  } from "../strength.js";
  import { elapsedMinutes, elapsedSeconds, formatElapsed } from "../timer.js";
  import { isExecuted } from "../status.js";
  import {
    discardSessionTimer,
    interactions,
    saveStrengthCompletion,
    settleStrengthLog,
    startSessionTimer,
    stopSessionTimer,
    takeRestoredSets,
  } from "../interactions.svelte.js";
  import { whole } from "../units.js";
  import { capitalised } from "../words.js";

  // `live` hands the log's counts to the screen, whose one primary action logs what is left as
  // prescribed (`logAll`, m003 TASK-011): the sets as the athlete has them, before any autosave.
  // `after` is the screen's row directly under the sets, where that action sits: next to what it
  // logs, before the record of how the session went.
  let { session, locked = false, live = $bindable(null), after = null } = $props();
  // Draft state intentionally snapshots this session; server refetches must not
  // overwrite in-progress inputs while the athlete is between autosaves.
  // svelte-ignore state_referenced_locally
  let draft = $state(createStrengthDraft(session));
  // Open the first exercise still holding pending sets — on a finished session
  // that is null, so a completed log opens flat, as does one the watch recorded.
  // svelte-ignore state_referenced_locally
  let openKey = $state(locked ? null : nextPendingExercise(draft, null));
  let saveState = $state("idle");

  // Top set and volume load are the only things the old server-side roll-up
  // carried that the exercise list doesn't. Fold them in here, keyed by plan
  // coordinates, so the roll-up's dots don't have to be shown a second time.
  const metrics = $derived(new Map(
    (session.execution?.strength?.exercises ?? []).map((row) => [
      exerciseKey(row.block_index, row.item_index),
      [
        row.top_set_label ? `Top ${row.top_set_label}` : null,
        row.volume_load != null ? `${whole(row.volume_load)} ${row.load_unit} volume` : null,
      ].filter(Boolean),
    ]),
  ));

  const savedAt = $derived(interactions.strengthSavedAt[session.id]);
  const saveError = $derived(interactions.writeErrors[`strength:${session.id}`]);
  const issues = $derived(strengthDraftIssues(draft));
  const progress = $derived(strengthProgress(draft));
  const saveLabel = $derived(
    saveState === "saving" ? "Saving…"
    : saveState === "needs_input" ? "Saved · needs input"
    : saveState === "saved" || savedAt ? "Saved"
    : "Autosaves",
  );
  const saveQueue = createStrengthSaveQueue({
    // Before each save, what a save whose answer was unread brought back is read and taken in
    // (`settleStrengthLog`): the log saves whole, so a blank row would overwrite a set it holds.
    ready: () => {
      const settled = settleStrengthLog(session.id);
      if (settled === true) { takeInRestoredSets(); return true; }
      return settled.then((ok) => { if (ok) takeInRestoredSets(); return ok; });
    },
    snapshot: () => ({ payload: serializeStrengthDraft(draft), issues: strengthDraftIssues(draft) }),
    save: (payload) => saveStrengthCompletion(session.id, payload, draft),
    onSaved: (payload) => markStrengthDraftSaved(draft, payload),
    onState: (state) => { saveState = state; },
  });

  // The clock. Its start instant lives in a row, not here — a reload, a phone
  // that sleeps in a gym bag, or a dropped connection all come back to the same
  // running session (see traen/interactions/store.py::start_timer).
  const timer = $derived(interactions.timers[session.id] ?? null);
  // A start, stop or discard of the clock that did not land, in the bar beside the clock.
  const clockError = $derived(interactions.writeErrors[`timer:${session.id}`] ?? null);
  let now = $state(Date.now());
  let starting = $state(false);
  // Until the athlete types a duration the clock proposes it; from the first
  // keystroke the number is theirs and nothing overwrites it.
  let durationEdited = $state(false);
  const elapsed = $derived(elapsedSeconds(timer, now));

  $effect(() => {
    if (!timer?.running) return;
    const tick = setInterval(() => { now = Date.now(); }, 1000);
    return () => clearInterval(tick);
  });
  // A duration that comes from anywhere but the athlete's keystrokes: the form holds it from here on, and
  // a save says it (`serializeStrengthDraft`).
  function holdDuration(minutes) {
    draft.duration_minutes = minutes;
    draft.held.duration_minutes = true;
  }
  $effect(() => {
    if (timer?.running && !durationEdited) holdDuration(elapsedMinutes(elapsed));
  });
  // A tick brought a kept log back, and this draft is a snapshot that never saw it. It saves a whole log,
  // so a blank row would overwrite its set on the next autosave: take in what the answer names.
  function takeInRestoredSets() {
    const restored = takeRestoredSets(session.id, draft);
    if (!restored) return;
    adoptRestoredSets(draft, restored.sets);
    if (!durationEdited && !timer?.running && restored.duration_minutes != null) {
      holdDuration(restored.duration_minutes);
    }
  }
  // Tracks only that this session has an answer: taking it writes the store, and reading the draft here
  // would re-run this on every keystroke.
  $effect(() => {
    if (interactions.strengthRestored[session.id]) untrack(takeInRestoredSets);
  });

  function toggleOpen(key) { openKey = openKey === key ? null : key; }
  function queueSave() {
    if (locked) return;
    saveQueue.queue();
  }
  function saveNow() {
    return saveQueue.flush({ force: true });
  }
  function durationEdit() {
    durationEdited = true;
    draft.held.duration_minutes = true;
    queueSave();
  }
  async function startClock() {
    if (locked || starting) return;
    starting = true;
    try { await startSessionTimer(session.id); } finally { starting = false; }
  }
  function discardClock() {
    if (timer?.running
      && !window.confirm("Discard the running clock? Its start time is gone for good.")) return;
    void discardSessionTimer(session.id);
  }
  // The save that ends the session ends the clock with it: stop it, take the
  // server's total as the duration, then flush. A stop that doesn't land falls
  // back to the reading already on screen rather than losing the total.
  async function finishSession() {
    if (timer?.running) {
      const stopped = await stopSessionTimer(session.id);
      if (!durationEdited) holdDuration(elapsedMinutes(stopped?.elapsed_seconds ?? elapsed));
    }
    return saveNow();
  }

  // Auto-advance fires only on a discrete confirm — never while typing, which
  // would collapse the field under the athlete's finger mid-entry. An exercise that has just asked how
  // many reps were left stays open for the answer, which moves on in its place.
  function advance(blockIndex, itemIndex) {
    const key = exerciseKey(blockIndex, itemIndex);
    if (rowsForExercise(draft, blockIndex, itemIndex).some((row) => row.status === "pending")) return;
    if (!unsaid().includes(key)) openKey = onward(key);
  }
  /** The set of an exercise whose reps left are asked for, or null (`repsLeftRow`). */
  const askedRow = (item, blockIndex, itemIndex) =>
    (item.rep_max ? repsLeftRow(rowsForExercise(draft, blockIndex, itemIndex)) : null);
  /** The exercises whose reps left are asked for and not said yet, in plan order. */
  const unsaid = () => session.structure.blocks.flatMap((block, b) => block.items.map((item, i) => {
    const row = askedRow(item, b, i);
    return row && repsLeftOf(row) == null ? exerciseKey(b, i) : null;
  })).filter(Boolean);
  /** What opens after `key`: the next exercise with sets to log, and with none the first still asking. */
  const onward = (key) => nextPendingExercise(draft, key) ?? unsaid()[0] ?? null;
  function wasIncomplete(blockIndex, itemIndex) {
    return rowsForExercise(draft, blockIndex, itemIndex).some((row) => row.status === "pending");
  }

  function confirm(row) {
    const incomplete = wasIncomplete(row.block_index, row.item_index);
    if (!setAsPrescribed(row)) return;
    queueSave();
    if (incomplete) advance(row.block_index, row.item_index);
  }
  function skip(row) {
    const incomplete = wasIncomplete(row.block_index, row.item_index);
    row.status = row.status === "skipped" ? "pending" : "skipped";
    row.actual_reps = null;
    row.actual_seconds = null;
    row.actual_load = null;
    row.effort = null;
    queueSave();
    if (incomplete) advance(row.block_index, row.item_index);
  }
  function pickLeft(row, left) {
    const first = repsLeftOf(row) == null;
    row.effort = repsLeftOf(row) === left ? null : { mode: "rir", value: left };
    queueSave();
    // The exercise stays open while it has a set to do, and when nothing is left to log or to say.
    const key = exerciseKey(row.block_index, row.item_index);
    if (first && !wasIncomplete(row.block_index, row.item_index)) openKey = onward(key) ?? key;
  }
  function exact(row, field, event) {
    editExact(row, field, event.currentTarget.value);
    queueSave();
  }
  function roundDone(blockIndex, round) {
    if (!confirmRound(draft, blockIndex, round)) return;
    queueSave();
    // A superset cycles through the same members every round, so finishing one
    // round is not a reason to move — and moving would collapse a member the
    // athlete is still typing into. Advance only once the block is fully logged.
    if (currentRound(draft, blockIndex) == null) {
      openKey = unsaid().find((key) => key.startsWith(`${blockIndex}:`)) ?? onward(openKey);
    }
  }
  $effect(() => {
    live = { planned: progress.planned, logged: progress.logged, pending: progress.pending };
  });

  // "Log all sets" logs what is left, and it confirms only what stays pending: never over a kept log
  // (WORKLOG D25). On a session with no completion yet that is not known until a save answers, so the
  // first save states only what is stated, the form takes the answer in, and only then is the rest
  // confirmed. Taken here too, not left to the effect: leaving the screen mid-way stops the effect, not
  // this. A failed save marks nothing, so the rows and the button stay. A session already done keeps its
  // one save.
  let loggingAll = false;
  export async function logAll() {
    if (locked || loggingAll) return;
    loggingAll = true;
    try {
      const fresh = !isExecuted(session.status);
      if (fresh) {
        if (!(await saveNow())) return;
        takeInRestoredSets();
      }
      const marked = markAllAsPrescribed(draft);
      openKey = onward(openKey);
      if (marked || !fresh) await saveNow();
    } finally {
      loggingAll = false;
    }
  }
  /** An exercise's effort, tempo and rest, as its open panel says them. */
  const panelFacts = (item) => [item.effort_label, item.tempo ? `Tempo ${item.tempo}` : null, item.rest_label].filter(Boolean);
  /** Whether a block's kind and its title say the same word ("main" and "Main"). */
  const sameWords = (a, b) => String(a ?? "").trim().toLowerCase() === String(b ?? "").trim().toLowerCase();
  /** The line under a block's title: its kind where blocks differ by it and the title does not say it, and a
   *  round group's format. Not its rounds: each exercise's dose says them ("2 × 8/side"), and "2 rounds"
   *  over it read as four sets each (the design critic of 2026-12-03). */
  const blockLine = (block, group) => [
    session.structure.blocks.length < 2 || sameWords(block.block_type, block.title) ? null : capitalised(block.block_type),
    group ? block.format_label : null,
  ].filter(Boolean).join(" · ");
    function issueFor(row) {
    const value = `${row.block_index}:${row.item_index}:${row.set_index}`;
    return issues.find((issue) => issue.key === value)?.message ?? null;
  }

  // Leaving immediately after a tap must start the pending save, not cancel it.
  onDestroy(() => { void saveQueue.destroy(); });
</script>

{#snippet clockHint()}
  {#if timer?.running}
    <p class="clockhint">
      The clock is running: {formatElapsed(elapsed)}{durationEdited ? ", but the duration above is yours to keep" : ", and it fills in the duration above"}.
      Finishing stops it.
    </p>
  {:else if timer}
    <p class="clockhint">Timed at {formatElapsed(elapsed)}.</p>
  {/if}
{/snippet}

{#snippet exercise(item, blockIndex, itemIndex)}
  {@const key = exerciseKey(blockIndex, itemIndex)}
  {@const rows = rowsForExercise(draft, blockIndex, itemIndex)}
  {@const state = exerciseState(rows)}
  {@const open = openKey === key}
  <article class="exercise" class:nice={item.priority === "nice_to_have"} data-state={state}>
    {#snippet head()}
      <span class="move">
        <span class="titleline">
          <strong>{item.title}</strong>
          <span class="right">
            {#if rows.length && (!locked || rows.some((row) => row.status !== "pending"))}
              <SetDots
                outcomes={rows.map(liveOutcome)}
                label={`${rows.filter((row) => row.status !== "pending").length} of ${rows.length} sets logged`}
              />
            {/if}
            <!-- The dots are the state; the caret is the only thing saying the
                 card opens. Quiet, but it has to be there. -->
            {#if !locked}<svg class="caret" class:open viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>{/if}
          </span>
        </span>
        <span class="targets tnum">
          {item.dose_label ?? ""}
          {#if item.load_label}<i>{item.load_label}</i>{/if}
          <!-- On a row to read, the rest of the dose joins its line, as a session row's meta line holds its figures. -->
          {#if locked}{#each panelFacts(item) as fact (fact)}<i>{fact}</i>{/each}{/if}
        </span>
        {#if metrics.get(key)?.length}
          <span class="metrics tnum">{metrics.get(key).join(" · ")}</span>
        {/if}
      </span>
    {/snippet}
    {#if locked}
      <div class="exercisehead flat">{@render head()}</div>
    {:else}
      <button class="exercisehead" aria-expanded={open} onclick={() => toggleOpen(key)}>{@render head()}</button>
    {/if}

    {#if open || locked}
      <div class="panel">
        {#if !locked && panelFacts(item).length}
          <p class="panelmeta tnum">
            {#if item.effort_label}<span>{item.effort_label}</span>{/if}
            {#if item.tempo}<span>Tempo {item.tempo}</span>{/if}
            {#if item.rest_label}<span>{item.rest_label}</span>{/if}
          </p>
        {/if}
        {#if item.cue}<p class="cue">{item.cue}</p>{/if}
        {#if item.regression}<p class="cue">If needed: {item.regression}</p>{/if}

        {#if rows.length && !locked}
          {@const asked = askedRow(item, blockIndex, itemIndex)}
          <div class="settable">
            {#each rows as row (row.set_index)}
              {@const outcome = liveOutcome(row)}
              <div class="setrow" class:skipped={row.status === "skipped"}>
                <button
                  class="check"
                  data-outcome={outcome}
                  class:exact={row.status === "done"}
                  aria-label={row.status === "done"
                    ? `Set ${row.set_index} logged exactly`
                    : `Set ${row.set_index} as prescribed`}
                  aria-pressed={row.status === "as_prescribed" || row.status === "done"}
                  disabled={locked || row.status === "skipped" || row.status === "done"}
                  onclick={() => confirm(row)}
                >{#if row.status !== "pending" && row.status !== "skipped"}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5 5 9l4.5-6" /></svg>{/if}</button>
                <span class="setno tnum">{row.set_index}</span>
                <input
                  class="ghost"
                  type="number" min={row.mode === "time" ? "0.5" : "0"} max={row.mode === "time" ? "3600" : "1000"} step={row.mode === "time" ? "0.5" : "1"}
                  inputmode={row.mode === "time" ? "decimal" : "numeric"}
                  value={row.mode === "time" ? row.actual_seconds ?? "" : row.actual_reps ?? ""}
                  placeholder={strengthTargetLabel(row)} disabled={locked || row.status === "skipped"}
                  aria-label={`Set ${row.set_index} actual ${row.mode === "time" ? "seconds" : "reps"}`}
                  oninput={(event) => exact(row, row.mode === "time" ? "actual_seconds" : "actual_reps", event)}
                />
                {#if row.load_semantics === "bodyweight"}
                  <!-- Nothing to load: the exercise's line says "Bodyweight" where the plan does ("BW" on
                       every set was shorthand to decode, the design audit of 2026-12-03). -->
                  <span class="bodyweight"></span>
                {:else}
                  <input
                    class="ghost"
                    class:prescribed={row.target_load_min != null || row.target_load_max != null}
                    type="number" min="0" max="2000" step="0.5" inputmode="decimal" value={row.actual_load ?? ""}
                    placeholder={strengthLoadLabel(row)} disabled={locked || row.status === "skipped"}
                    aria-label={`Set ${row.set_index} actual load`}
                    oninput={(event) => exact(row, "actual_load", event)}
                  />
                {/if}
                <span class="slack"></span>
                <button
                  class="skip" class:on={row.status === "skipped"} disabled={locked}
                  aria-label={`Skip set ${row.set_index}`} aria-pressed={row.status === "skipped"}
                  onclick={() => skip(row)}
                ><span aria-hidden="true">Skip</span></button>
                {#if issueFor(row)}
                  <span class="rowissue">{issueFor(row)}</span>
                {:else if outcome !== "pending" && outcome !== "on_target" && outcome !== "skipped"}
                  <span class="rowissue outcome">{capitalised(outcome.replaceAll("_", " "))}</span>
                {/if}
                {#if row === asked}
                  <div class="left">
                    <p>How many more reps could you have done?</p>
                    <Scale values={REPS_LEFT} chosen={repsLeftOf(row)} label={`Set ${row.set_index}: how many more reps could you have done?`}
                           textOf={(n) => (n === REPS_LEFT.at(-1) ? `${n}+` : n)} onpick={(n) => pickLeft(row, n)} />
                  </div>
                {/if}
              </div>
            {/each}
          </div>
        {/if}
        {#if item.progression}<StrengthProgression progression={item.progression} />{/if}
      </div>
    {/if}
  </article>
{/snippet}

<div class="workout">
  {#if locked}
    <p class="watchline">Planned</p>
  {:else}
  <div class="statusbar">
    <div class="count">
      <span class="counts tnum">
        <strong>{progress.logged}</strong> / {progress.planned} sets
      </span>
      <!-- The meter shows the way through the log; once every set is logged the count says it alone. -->
      {#if progress.pending}
        <span class="meter" aria-hidden="true">
          <span style="width: {progress.planned ? (progress.logged / progress.planned) * 100 : 0}%"></span>
        </span>
      {/if}
    </div>
      {#if timer}
        <span
          class="clock" class:running={timer.running} role="timer"
          aria-label={timer.running ? `Session running, ${formatElapsed(elapsed)}` : `Session took ${formatElapsed(elapsed)}`}
        >
          <span class="dot" aria-hidden="true"></span>
          <span class="tnum">{formatElapsed(elapsed)}</span>
        </span>
        <button class="clockoff" aria-label="Discard the session clock" onclick={discardClock}><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3 3l6 6M9 3l-6 6" /></svg></button>
      {:else if !isExecuted(session.status)}
        <!-- A clock times the session to come: a session already done has nothing left to start. -->
        <button class="start" disabled={starting} onclick={startClock}>Start session</button>
      {/if}
      {#if saveState === "error"}
        <button class="save retry" onclick={saveNow}>Couldn't save. Try again</button>
      {:else}
        <span class="save">{saveLabel}</span>
      {/if}
      {#if clockError}<p class="clockerror" role="alert">{clockError}</p>{/if}
  </div>
  {/if}

  <div class="blocks">
    {#each session.structure.blocks as block, blockIndex}
      {@const group = roundGroup(block)}
      {@const round = group?.rounds ? currentRound(draft, blockIndex) : null}
      <section class="block">
        <!-- One block titled as its kind ("Main") has nothing to head: the Exercises heading above says it. -->
        {#if session.structure.blocks.length > 1 || !sameWords(block.block_type, block.title) || (group && block.format_label)}
        <!-- The title, then one quiet line with what kind of block it is and how it runs ("Main · Flow ·
             2 rounds"): the kind sat over the title and the format beside it, and with the round counter
             under them the labels ran together (the design audit of 2026-12-03). The kind goes where the
             title says it ("Main" over "Main"); the format earns its place only where it changes how the
             block runs, which is exactly a round group ("Straight sets" restated the obvious). -->
        <header class="blockhead">
          <h3>{block.title}</h3>
          {#if blockLine(block, group)}<p class="blockline">{blockLine(block, group)}</p>{/if}
        </header>
        {/if}
        {#if block.summary}<p class="summary">{block.summary}</p>{/if}

        <div class="items" class:bracket={group}>
          {#if group && round && !locked}
            <div class="roundbar">
              <span class="roundlabel">Round {round} of {group.rounds}</span>
              <button class="rounddone" onclick={() => roundDone(blockIndex, round)}>Round {round} done</button>
            </div>
          {/if}
          {#each block.items as item, itemIndex}
            {#if item.kind === "note"}
              <p class="note">{item.title}</p>
            {:else}
              {@render exercise(item, blockIndex, itemIndex)}
            {/if}
          {/each}
        </div>
      </section>
    {/each}
  </div>

  {#if after}{@render after()}{/if}

  {#if !locked}
    <section class="tail">
      <div class="tailhead">
        <h3>After the session</h3>
      </div>
      <!-- The post-session record's own fields (ReportFields), with the duration this log keeps. -->
      <div class="record">
        <ReportFields bind:duration={draft.duration_minutes} ondurationinput={durationEdit} bind:effort={draft.rpe}
                      bind:feel={draft.feel} bind:notes={draft.notes} onedit={queueSave} hint={clockHint} />
      </div>
      {#if saveState === "error"}<p class="saveerror">{saveError ?? "Your latest changes are still here. Try saving again."}</p>{/if}
      <button class="savebutton" onclick={finishSession} disabled={saveState === "saving"}>
        {timer?.running ? "Finish session" : "Save session"}
      </button>
    </section>
  {/if}
</div>

<style>
  /* m003 TASK-011: sentence case, the type scale and the tokens; the screen's one primary action
     ("Log all sets") is the screen's, in `after`, so every button here is secondary:
     outlined in the control colour, at least 44 px tall. */
  .workout { display: flex; flex-direction: column; gap: var(--space-4); container-type: inline-size; }
  button { font-family: var(--font-ui); }
  svg { display: block; }

  /* Sticky session counter: the one always-visible answer to "where am I". */
  /* On the sheet's own surface, which it keeps while it sticks, over a hairline: never a well (DESIGN.md,
     principle 1). */
  .statusbar { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; align-items: center;
               gap: var(--space-2) var(--space-3); padding: var(--space-2) 0 var(--space-3);
               border-bottom: 1px solid var(--divider); background: var(--surface); }
  .count { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; flex: 1 1 150px; max-width: 300px; }
  .counts { font: 500 var(--fs-small) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .counts strong { font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .meter { display: block; height: 4px; border-radius: var(--r-bar); background: var(--pending-bar); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--done); transition: width var(--dur-2) var(--ease); }

  /* The clock: a start button until it runs, then the elapsed reading itself.
     Stopping is the finish button's job; the cross is only the way out of a start
     left running overnight. */
  .start, .rounddone, .savebutton, .retry {
    flex: none; min-height: 44px; padding: 0 var(--space-4); border: 1.5px solid var(--border-control);
    border-radius: var(--r-control); background: var(--surface); color: var(--ink-0);
    font: 600 var(--fs-ui) var(--font-ui); cursor: pointer; }
  .start:hover, .rounddone:hover, .savebutton:hover, .retry:hover { background: var(--surface-2); }
  .start:disabled, .savebutton:disabled { background: var(--surface-2); color: var(--ink-3); border-color: transparent; cursor: default; }
  .clock { flex: none; display: inline-flex; align-items: center; gap: var(--space-2); min-height: 44px;
           padding: 0 var(--space-3); border: 1.5px solid var(--border-control); border-radius: var(--r-control);
           background: var(--surface); font: 700 var(--fs-lead) var(--font-ui); font-variant-numeric: tabular-nums;
           color: var(--ink-2); }
  .clock.running { color: var(--ink-0); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ink-3); flex: 0 0 auto; }
  /* Running: the dot fills; the ticking seconds beside it show the clock is live, so nothing pulses. */
  .clock.running .dot { background: var(--done); }
  .clockoff { flex: none; width: 44px; height: 44px; padding: 0; border: 0; border-radius: var(--r-control);
              background: transparent; color: var(--ink-2); cursor: pointer; display: inline-grid; place-items: center; }
  .clockoff svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }
  .clockoff:hover { color: var(--missed); }
  .clockerror { flex: 1 1 100%; margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .save { flex: none; margin-left: auto; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }

  .blocks { display: flex; flex-direction: column; gap: var(--space-5); }
  .blockhead { display: flex; flex-direction: column; gap: 2px; }
  /* A block heads its exercises one level under the screen's Exercises heading; the record is a section of
     its own, at the section heading's level. */
  .blockhead h3 { margin: 0; font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-1); }
  .tail h3 { margin: 0; font: 700 var(--fs-lead)/1.3 var(--font-ui); color: var(--ink-0); }
  .blockline { margin: 0; font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  /* The list's label, as How it went labels its columns. */
  .watchline { margin: 0; font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .summary { margin: var(--space-1) 0 var(--space-2); font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); }
  .items { display: flex; flex-direction: column; margin-top: var(--space-1); }
  /* Superset/circuit members execute together: one bracket, one round counter. */
  .items.bracket { padding-left: var(--space-3); border-left: 2px solid var(--border-2); }
  .roundbar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .roundlabel { font: 600 var(--fs-small) var(--font-ui); color: var(--ink-1); }

  /* An exercise is a row of the sheet, its hairline between it and the next: never a card in the sheet
     (DESIGN.md, principle 1; the redesign of 2026-12-02). The dots are the whole progress story. */
  .exercise + .exercise, .note + .exercise, .exercise + .note { border-top: 1px solid var(--divider); }
  .exercise.nice .titleline strong::after { content: " · optional"; font-weight: 500; color: var(--ink-2); }
  .exercisehead { display: flex; width: 100%; min-height: 56px; align-items: center; gap: var(--space-3);
                  padding: var(--space-3) 0; background: transparent; border: 0; border-radius: var(--r-inner);
                  text-align: left; cursor: pointer; }
  /* A row of the plan to read: nothing opens, so nothing invites a tap; its panel follows close under it. */
  .exercisehead.flat { min-height: 0; padding-bottom: var(--space-1); cursor: default; }
  .move { display: flex; flex-direction: column; gap: 2px; min-width: 0; width: 100%; }
  .titleline { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .titleline strong { font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .exercise[data-state="done"] .titleline strong { color: var(--ink-1); }
  /* The dose under the title, quieter than it; the load after it as the system's parts are joined, by "·". */
  .targets { display: flex; flex-wrap: wrap; gap: var(--space-2); font: 600 var(--fs-ui) var(--font-ui);
             font-variant-numeric: tabular-nums; color: var(--ink-1); }
  .targets i { font-style: normal; font-weight: 500; color: var(--ink-2); }
  .targets i::before { content: "·" / ""; margin-right: var(--space-2); }
  .metrics { margin-top: 2px; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .right { display: flex; align-items: center; gap: var(--space-3); flex: none; }
  .caret { width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round;
           stroke-linejoin: round; transform: rotate(90deg); transition: transform var(--dur-1) var(--ease); }
  .caret.open { transform: rotate(-90deg); }

  .panel { padding: 0 0 var(--space-3); }
  .panelmeta { display: flex; flex-wrap: wrap; gap: var(--space-2); margin: 0 0 var(--space-2);
               font: 500 var(--fs-small) var(--font-ui); color: var(--ink-1); }
  .panelmeta span:not(:first-child) { padding-left: var(--space-2); border-left: 1px solid var(--border-2); }
  .cue { margin: 0 0 var(--space-2); font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); }

  /* One 44px line per set: state, number, dose, load, skip. */
  .settable { display: flex; flex-direction: column; }
  /* Capped input tracks + a slack column: a two-digit rep count has no business
     spanning 400px on a wide screen. On a phone the slack column collapses to
     zero and the two fields split the row as before. */
  .setrow { display: grid;
            grid-template-columns: 44px 16px minmax(0, 190px) minmax(0, 190px) minmax(0, 1fr) 44px;
            gap: 6px; align-items: center; min-height: 48px; }
  .setrow.skipped .setno, .setrow.skipped input { text-decoration: line-through; color: var(--ink-2); }
  /* Full-cell hit targets; the visual box is inset so the row still reads at 44px. */
  .check { position: relative; width: 44px; height: 44px; padding: 0; border: 0;
           background: transparent; color: transparent; cursor: pointer; display: inline-grid; place-items: center; }
  /* A round mark, so a logged set is the system's tick in a green disc. */
  .check::before { content: ""; position: absolute; inset: 9px; border: 1.5px solid var(--border-control);
                   border-radius: 50%; background: var(--surface); }
  .check svg { position: relative; width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2;
               stroke-linecap: round; stroke-linejoin: round; }
  .check[data-outcome="on_target"] { color: var(--surface); }
  .check[data-outcome="on_target"]::before { background: var(--done); border-color: var(--done); }
  .check[data-outcome="under"], .check[data-outcome="over"], .check[data-outcome="adjusted"] { color: var(--surface); }
  .check[data-outcome="under"]::before, .check[data-outcome="over"]::before, .check[data-outcome="adjusted"]::before {
    background: var(--partial); border-color: var(--partial); }
  /* An exact entry reads as an outline so it is distinguishable from a confirmed range. */
  .check.exact { color: var(--done-ink); }
  .check.exact::before { background: var(--surface-2); border-color: var(--done); }
  .check.exact[data-outcome="under"], .check.exact[data-outcome="over"], .check.exact[data-outcome="adjusted"] { color: var(--partial); }
  .check.exact[data-outcome="under"]::before, .check.exact[data-outcome="over"]::before,
  .check.exact[data-outcome="adjusted"]::before { border-color: var(--partial); }
  .setno { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); text-align: center; }

  /* Ghost inputs: the target is the placeholder, the field appears on focus.
     A row with a real prescribed load keeps its border: that number is worth
     capturing, so it should look like somewhere to type. */
  input.ghost { border-color: transparent; background: transparent; padding: 0 6px; }
  input.ghost.prescribed { border-color: var(--border-control); background: var(--surface); }
  input.ghost:focus { border-color: var(--border-control); background: var(--surface); }
  /* No spinner: Chromium keeps its width even while hidden, and that width clipped the dose. */
  input.ghost { appearance: textfield; -moz-appearance: textfield; }
  input.ghost::-webkit-inner-spin-button, input.ghost::-webkit-outer-spin-button { -webkit-appearance: none; margin: 0; }
  input { box-sizing: border-box; min-height: 44px; width: 100%;
          border: 1px solid var(--border-control); border-radius: var(--r-input); background: var(--surface);
          color: var(--ink-0); padding: 0 var(--space-3); font: 600 var(--fs-body) var(--font-ui);
          font-variant-numeric: tabular-nums; }
  input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  /* The prescribed dose as the placeholder, a size down so "8 reps/side" holds in a phone's column. */
  input::placeholder { color: var(--ink-2); font-weight: 500; font-size: var(--fs-small); }
  .bodyweight { min-height: 44px; }
  /* Skip is an inline action, so an underlined word (DESIGN.md, principle 4); a cross read as delete. */
  .skip { width: 44px; height: 44px; padding: 0; border: 0; border-radius: var(--r-control); background: transparent;
          color: var(--ink-2); cursor: pointer; display: inline-grid; place-items: center;
          font: 500 var(--fs-meta) var(--font-ui); text-decoration: underline; text-underline-offset: 3px; }
  .skip:hover { color: var(--missed); }
  .skip.on { color: var(--missed); }
  .skip:disabled { text-decoration: none; color: var(--ink-3); }
  .rowissue { grid-column: 3 / -1; padding: 0 0 var(--space-2); font: 600 var(--fs-meta) var(--font-ui); color: var(--warn); }
  .left { grid-column: 1 / -1; padding: var(--space-1) 0 var(--space-3); }
  .left p { margin: 0 0 var(--space-2); font: 500 var(--fs-small) var(--font-ui); color: var(--ink-1); }
  .note { margin: var(--space-2) 2px; font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); }

  /* The record is a section of the sheet under its hairline, as the log's blocks are, not a well inside it. */
  .tail { padding-top: var(--space-4); border-top: 1px solid var(--divider); }
  .tailhead { display: flex; justify-content: space-between; gap: var(--space-3); align-items: start; }
  .record { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-3); }
  .clockhint { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .savebutton { margin-top: var(--space-3); }
  .saveerror { margin: var(--space-2) 0 0; color: var(--ink-2); font: 400 var(--fs-meta) var(--font-ui); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .check:focus-visible, .skip:focus-visible, .clockoff:focus-visible, .exercisehead:focus-visible { outline-offset: -2px; }
  button:disabled, input:disabled { cursor: default; }

  @container (max-width: 620px) {
    /* Phone: the counter takes the first row on its own, so the clock and its
       buttons get a full-width second row instead of three cramped columns. */
    .count { flex: 1 1 100%; max-width: none; }
    /* With no clock to offer (a session done, or read only), the save word keeps the counter's row. */
    .statusbar:not(:has(.start, .clock)) .count { flex-basis: 0; }
    /* The reps column holds its placeholder ("8 reps/side"); the load or BW takes what is left. */
    .setrow { grid-template-columns: 44px 14px minmax(88px, 1.6fr) minmax(44px, 1fr) 0 44px; gap: var(--space-1); }
  }
</style>
