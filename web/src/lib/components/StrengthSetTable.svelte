<script>
  // The exercise list IS the page; the open exercise is the cursor.
  //
  // At rest every exercise is one row: title, dose, and a dot per planned set.
  // Opening one reveals its sets as single 44px lines; confirming the last set
  // collapses it and opens the next unlogged exercise. A sticky bar carries the
  // session counter, so "where am I" never requires a scroll. The log itself is
  // StrengthLog, which the one-set view (StrengthLive) writes too.
  //
  // `locked`: the watch recorded the session (`completionLocked`), so nothing is logged here. The log
  // is then the plan to read, headed "Planned" as How it went heads its column: each exercise one flat
  // row, its dose, rest and cue in view, with no counter, no dot per set, no tick, no Skip and nothing
  // to open. Those read "0 / 8 sets" and greyed controls under a done session (the design audit of
  // 2026-12-03), and a sentence saying so explained the system (its critic). What a set already
  // holds still shows (its dots, the top set). A session dated after today is read the same way (`reading`), without the
  // heading and with last time's sets: its log is refused until its day (BH-49), and every tick said "Couldn't save".
  import Button from "./Button.svelte";
  import ReportFields from "./ReportFields.svelte";
  import Scale from "./Scale.svelte";
  import SetDots from "./SetDots.svelte";
  import StrengthProgression from "./StrengthProgression.svelte";
  import {
    REPS_LEFT,
    amountUnit,
    besideLine,
    canRecord,
    currentRound,
    exerciseKey,
    exerciseState,
    isAsPlanned,
    liveOutcome,
    loadName,
    repsLeftOf,
    roundGroup,
    rowKey,
    rowsForExercise,
    setLabel,
    setsLine,
    strengthLoadLabel,
    strengthTargetLabel,
    takesLoad,
  } from "../strength.js";
  import { StrengthLog } from "../strengthLog.svelte.js";
  import { formatElapsed } from "../timer.js";
  import { interactions, strengthRefused } from "../interactions.svelte.js";
  import { shortDate } from "../dates.js";
  import { whole } from "../units.js";
  import { capitalised, count } from "../words.js";

  // `log` hands the log to the screen, whose Start opens the one-set view over it (StrengthLive). `bulk`: logging
  // what is left is the screen's primary action, on a session of a day gone by.
  const uid = $props.id();
  let { session, locked = false, bulk = false, log = $bindable(null) } = $props();
  // The log is of the session it opens on, for as long as the list stands (App keys the page by its session).
  const reading = $derived(locked || session.status === "planned");
  const own = new StrengthLog(() => session, () => reading);
  $effect(() => { log = own; });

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

  const saveError = $derived(interactions.writeErrors[`strength:${session.id}`]);
  // A start, stop or discard of the clock that did not land, in the bar beside the clock.
  const clockError = $derived(interactions.writeErrors[`timer:${session.id}`] ?? null);
  const saveLabel = $derived(
    own.saveState === "saving" ? "Saving…"
    : own.saveState === "needs_input" ? "Saved · needs input"
    : own.saveState === "saved" || interactions.strengthSavedAt[session.id] ? "Saved"
    : "Autosaves",
  );
  const { required } = $derived(own.progress);
  /** What "Log all" logs, an exercise each: "Back squat 3, Pull-up 2". */
  const left = $derived([...new Set(own.left.map((row) => row.title))]
    .map((title) => `${title} ${own.left.filter((row) => row.title === title).length}`).join(", "));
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
  const issueFor = (row) => own.issues.find((issue) => issue.key === rowKey(row))?.message ?? null;

  // A set's two fields: what the athlete typed or logged, over what a tap on the tick would log. The plan's own range
  // stands in the exercise's line, so a value never hides it.
  const amountField = (row) => (row.mode === "time" ? "actual_seconds" : "actual_reps");
  const amountOf = (row, values) => (row.mode === "time" ? values.seconds : values.reps);
  const held = (row, field) => row.typed?.[field] ?? row[field] ?? "";
  /** A set's prescription in words: "5 reps, 107.5 kg". */
  const planOf = (row) => [strengthTargetLabel(row), takesLoad(row) ? strengthLoadLabel(row) : null].filter(Boolean).join(", ");
  /** What a set is, or would be, logged at, for its tick's name. */
  const saidAs = (row, values) =>
    (canRecord(row, values) && !isAsPlanned(row, values) ? `at ${setLabel(row, values)}` : "as prescribed");
</script>

{#snippet clockHint()}
  {#if own.timer?.running}
    <p class="clockhint">
      The clock is running: {formatElapsed(own.elapsed)}{own.durationEdited ? ", but the duration above is yours to keep"
        : own.forgotten ? ". The duration above ends at your last set" : ", and it fills in the duration above"}.
      Finishing stops it.
    </p>
  {:else if own.timer}
    <p class="clockhint">Timed at {formatElapsed(own.elapsed)}.</p>
  {/if}
{/snippet}

{#snippet field(row, name, shown, word)}
  <input
    type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off"
    value={held(row, name)} placeholder={shown} disabled={row.status === "skipped"}
    aria-label={`Set ${row.set_index} ${word}`}
    oninput={(event) => own.type(row, name, event.currentTarget.value)}
    onchange={() => own.commit(row)} onblur={() => own.commit(row)}
  />
{/snippet}

{#snippet exercise(item, blockIndex, itemIndex)}
  {@const key = exerciseKey(blockIndex, itemIndex)}
  {@const rows = rowsForExercise(own.draft, blockIndex, itemIndex)}
  {@const state = exerciseState(rows)}
  {@const open = own.openKey === key}
  <article class="exercise" class:nice={item.priority === "nice_to_have"} data-state={state}>
    {#snippet head()}
      <span class="move">
        <span class="titleline">
          <strong>{item.title}</strong>
          <span class="right">
            {#if rows.length && (!reading || rows.some((row) => row.status !== "pending"))}
              <SetDots
                outcomes={rows.map(liveOutcome)}
                label={`${rows.filter((row) => row.status !== "pending").length} of ${rows.length} sets logged`}
              />
            {/if}
            <!-- The dots are the state; the caret is the only thing saying the
                 card opens. Quiet, but it has to be there. -->
            {#if !reading}<svg class="caret" class:open viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>{/if}
          </span>
        </span>
        <span class="targets tnum">
          {item.dose_label ?? ""}
          {#if item.load_label}<i>{item.load_label}</i>{/if}
          <!-- On a row to read, the rest of the dose joins its line, as a session row's meta line holds its figures. -->
          {#if reading}{#each panelFacts(item) as fact (fact)}<i>{fact}</i>{/each}{/if}
        </span>
        {#if metrics.get(key)?.length}
          <span class="metrics tnum">{metrics.get(key).join(" · ")}</span>
        {/if}
      </span>
    {/snippet}
    {#if reading}
      <div class="exercisehead flat">{@render head()}</div>
    {:else}
      <button class="exercisehead" aria-expanded={open} onclick={() => own.toggleOpen(key)}>{@render head()}</button>
    {/if}

    {#if open || reading}
      <div class="panel">
        {#if !reading && panelFacts(item).length}
          <p class="panelmeta tnum">
            {#if item.effort_label}<span>{item.effort_label}</span>{/if}
            {#if item.tempo}<span>Tempo {item.tempo}</span>{/if}
            {#if item.rest_label}<span>{item.rest_label}</span>{/if}
          </p>
        {/if}
        {#if item.load_note}<p class="cue">{capitalised(item.load_note)}</p>{/if}
        {#if item.cue}<p class="cue">{item.cue}</p>{/if}
        {#if item.regression}<p class="cue">If needed: {item.regression}</p>{/if}

        {#if item.last && !locked}<p class="cue tnum">Last time, {shortDate(item.last.date)}: {item.last.label}</p>{/if}

        {#if rows.length && !reading}
          {@const asked = own.asked(blockIndex, itemIndex)}
          <div class="settable">
            <!-- What the figures under them are, once: a unit in each field left no room for "107.5" at 360 px. -->
            <div class="setrow units" aria-hidden="true">
              <span></span><span></span><span>{amountUnit(rows[0])}</span>
              {#if rows.some(takesLoad)}<span>{loadName(rows.find(takesLoad))}</span>{/if}
            </div>
            {#each rows as row (row.set_index)}
              {@const outcome = liveOutcome(row)}
              {@const values = own.valuesOf(row)}
              {@const skipped = row.status === "skipped"}
              {@const logged = !skipped && row.status !== "pending"}
              <div class="setrow" class:skipped>
                <button
                  class="check"
                  data-outcome={outcome}
                  class:exact={row.status === "done"}
                  aria-label={`Set ${row.set_index} ${saidAs(row, values)}`}
                  aria-pressed={logged}
                  onclick={() => own.tick(row)}
                >{#if logged}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5 5 9l4.5-6" /></svg>{/if}</button>
                <span class="setno tnum">{row.set_index}</span>
                {@render field(row, amountField(row), amountOf(row, values) ?? strengthTargetLabel(row).split(" ")[0],
                               row.mode === "time" ? "seconds" : "reps")}
                {#if takesLoad(row)}
                  {@render field(row, "actual_load", values.load ?? strengthLoadLabel(row).split(" ")[0], "load")}
                {:else}
                  <!-- Nothing to load: the exercise's line says "Bodyweight" where the plan does ("BW" on
                       every set was shorthand to decode, the design audit of 2026-12-03). -->
                  <span class="bodyweight"></span>
                {/if}
                <span class="slack"></span>
                {#if row.status === "pending"}
                  <button class="skip" aria-label={`Skip set ${row.set_index}`} onclick={() => own.skip(row)}><span aria-hidden="true">Skip</span></button>
                {:else}
                  <button class="skip" aria-label={`Undo set ${row.set_index}`} onclick={() => own.undo(row)}><span aria-hidden="true">Undo</span></button>
                {/if}
                {#if issueFor(row)}
                  <span class="rowissue">{issueFor(row)}</span>
                {:else if !["pending", "on_target", "skipped"].includes(outcome)}
                  <span class="rowissue outcome">{capitalised(outcome.replaceAll("_", " "))}{outcome === "extra" ? "" : `, planned ${planOf(row)}`}</span>
                {/if}
                {#if row === asked}
                  <div class="left">
                    <p>How many more reps could you have done?</p>
                    <Scale values={REPS_LEFT} chosen={repsLeftOf(row)} label={`Set ${row.set_index}: how many more reps could you have done?`}
                           textOf={(n) => (n === REPS_LEFT.at(-1) ? `${n}+` : n)} onpick={(n) => own.pickLeft(row, n)} />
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
  {:else if !reading}
  <div class="statusbar">
    <div class="count">
      <span class="counts tnum">
        <strong>{setsLine(own.progress)}</strong>{#if besideLine(own.progress)}<span>{besideLine(own.progress)}</span>{/if}
      </span>
      <!-- The meter shows the way through the log; once every required set is logged the count says it alone. -->
      {#if required.pending}
        <span class="meter" aria-hidden="true">
          <span style="width: {(1 - required.pending / required.planned) * 100}%"></span>
        </span>
      {/if}
    </div>
      {#if own.timer}
        <span
          class="clock" class:running={own.timer.running} role="timer"
          aria-label={own.timer.running ? `Session running, ${formatElapsed(own.elapsed)}` : `Session took ${formatElapsed(own.elapsed)}`}
        >
          <span class="dot" aria-hidden="true"></span>
          <span class="tnum">{formatElapsed(own.elapsed)}</span>
        </span>
        <button class="clockoff" aria-label="Discard the session clock" onclick={() => own.discardClock()}><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3 3l6 6M9 3l-6 6" /></svg></button>
      {/if}
      {#if own.saveState === "error"}
        <button class="save retry" onclick={() => own.saveNow()}>{strengthRefused(session.id) ? "Couldn't save. Try again" : "Waiting to sync. Try now"}</button>
      {:else}
        <span class="save">{saveLabel}</span>
      {/if}
      {#if clockError}<p class="clockerror" role="alert">{clockError}</p>{/if}
  </div>
  {/if}

  <div class="blocks">
    {#each session.structure.blocks as block, blockIndex}
      {@const group = roundGroup(block)}
      {@const round = group?.rounds ? currentRound(own.draft, blockIndex) : null}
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
          {#if group && round && !reading}
            <div class="roundbar">
              <span class="roundlabel">Round {round} of {group.rounds}</span>
              <button class="rounddone" onclick={() => own.roundDone(blockIndex, round)}>Round {round} done</button>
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

  {#if !reading && (left || own.bulk)}
    <!-- Every required set in one tap, for a session logged after it was done, saying what it logs. -->
    <div class="logall">
      {#if left}
        <Button variant={bulk ? "primary" : "secondary"} full chevron={false} aria-describedby="{uid}-all"
                onclick={() => own.logAll()}>{required.done ? "Log remaining sets" : "Log all sets"}</Button>
        <p class="hint" id="{uid}-all">As planned: {left}.{own.progress.optional.pending ? " Optional sets stay open." : ""}</p>
      {:else}
        <p class="hint">{count(own.bulk.length, "set")} logged as planned. <button class="undoall" onclick={() => own.undoAll()}>Undo</button></p>
      {/if}
    </div>
  {/if}

  {#if !reading}
    <section class="tail">
      <div class="tailhead">
        <h3>After the session</h3>
      </div>
      <!-- The post-session record's own fields (ReportFields), with the duration this log keeps. -->
      <div class="record">
        <ReportFields bind:duration={own.draft.duration_minutes} ondurationinput={() => own.durationTyped()} bind:effort={own.draft.rpe}
                      bind:feel={own.draft.feel} bind:notes={own.draft.notes} onedit={() => own.queueSave()} hint={clockHint} />
      </div>
      {#if own.saveState === "error"}<p class="saveerror">{saveError ?? "Your latest changes are still here. Try saving again."}</p>{/if}
      <button class="savebutton" onclick={() => own.finish()} disabled={own.saveState === "saving"}>
        {own.timer?.running ? "Finish session" : "Save session"}
      </button>
    </section>
  {/if}
</div>

<style>
  /* m003 TASK-011: sentence case, the type scale and the tokens; the screen's one primary action
     is Start or Resume on its card, so every button here is secondary: outlined in the control
     colour, at least 44 px tall ("Log all sets" is the primary one on a day gone by, `bulk`). */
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
  .counts { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--space-2); font: 500 var(--fs-small) var(--font-ui);
            color: var(--ink-2); white-space: nowrap; }
  .counts strong { font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .meter { display: block; height: 4px; border-radius: var(--r-bar); background: var(--pending-bar); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--done); transition: width var(--dur-2) var(--ease); }

  /* The clock: the elapsed reading itself.
     Stopping is the finish button's job; the cross is only the way out of a start
     left running overnight. */
  .rounddone, .savebutton, .retry {
    flex: none; min-height: 44px; padding: 0 var(--space-4); border: 1.5px solid var(--border-control);
    border-radius: var(--r-control); background: var(--surface); color: var(--ink-0);
    font: 600 var(--fs-ui) var(--font-ui); cursor: pointer; }
  .rounddone:hover, .savebutton:hover, .retry:hover { background: var(--surface-2); }
  .savebutton:disabled { background: var(--surface-2); color: var(--ink-3); border-color: transparent; cursor: default; }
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
  .setrow.skipped .setno, .setrow.skipped input::placeholder { text-decoration: line-through; color: var(--ink-2); }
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

  /* A field holds a figure and nothing else, its unit heading the column. Text fields, so a decimal comma is taken
     as typed and no spinner takes a figure's room. */
  input { box-sizing: border-box; min-height: 44px; width: 100%;
          border: 1px solid var(--border-control); border-radius: var(--r-input); background: var(--surface);
          color: var(--ink-0); padding: 0 var(--space-2); font: 600 var(--fs-body) var(--font-ui);
          font-variant-numeric: tabular-nums; }
  input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  input:disabled { border-color: transparent; background: transparent; }
  input::placeholder { color: var(--ink-2); font-weight: 500; }
  .setrow.units { min-height: 0; padding-bottom: 2px; }
  .units span { padding-left: var(--space-2); font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .bodyweight { min-height: 44px; }
  /* Skip is an inline action, so an underlined word (DESIGN.md, principle 4); a cross read as delete. */
  .skip { width: 44px; height: 44px; padding: 0; border: 0; border-radius: var(--r-control); background: transparent;
          color: var(--ink-2); cursor: pointer; display: inline-grid; place-items: center;
          font: 500 var(--fs-meta) var(--font-ui); text-decoration: underline; text-underline-offset: 3px; }
  .skip:hover { color: var(--ink-0); }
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
  .logall { display: flex; flex-direction: column; gap: var(--space-2); }
  .hint { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); text-align: center; }
  .undoall { min-height: 44px; padding: 0 var(--space-2); border: 0; background: none; cursor: pointer;
             font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .saveerror { margin: var(--space-2) 0 0; color: var(--ink-2); font: 400 var(--fs-meta) var(--font-ui); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .check:focus-visible, .skip:focus-visible, .clockoff:focus-visible, .exercisehead:focus-visible { outline-offset: -2px; }
  button:disabled, input:disabled { cursor: default; }

  @container (max-width: 620px) {
    /* Phone: the counter takes the first row on its own, so the clock and its
       buttons get a full-width second row instead of three cramped columns. */
    .count { flex: 1 1 100%; max-width: none; }
    /* With no clock to offer (a session done, or read only), the save word keeps the counter's row. */
    .statusbar:not(:has(.clock)) .count { flex-basis: 0; }
    .setrow { grid-template-columns: 44px 14px minmax(0, 1fr) minmax(0, 1fr) 0 44px; gap: var(--space-1); }
  }
</style>
