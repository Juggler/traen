<script>
  // A strength session one set at a time, over the whole screen (route #/session/<id>/log): the set to do now with
  // its load and reps to correct, the rest after it, and a short review at the end. The exercise list under it
  // (StrengthSetTable) is the same log, so nothing here is a second record.
  //
  // One place for each thing, whatever the phase: what was logged last stands on top with its Undo, and the one orange
  // button stands at the foot, where the thumb is. Logging a set starts the plan's rest, which ends by itself into the
  // next set; a skipped set starts none. The phone's Back, the arrow and Escape put it away and the clock runs on.
  import { flushSync, tick } from "svelte";
  import Button from "./Button.svelte";
  import ReportFields from "./ReportFields.svelte";
  import Scale from "./Scale.svelte";
  import SetDots from "./SetDots.svelte";
  import Sheet from "./Sheet.svelte";
  import { clearKeyboard } from "../clearKeyboard.js";
  import { shortDate } from "../dates.js";
  import { trapFocus } from "../focusTrap.js";
  import { interactions, strengthRefused } from "../interactions.svelte.js";
  import {
    REPS_LEFT, amountUnit, besideLine, canRecord, exerciseKey, isAsPlanned, liveOutcome, loadName, loggedLabel, repsLeftOf,
    rowKey, setLabel, setsLine, strengthLoadLabel, strengthTargetLabel, takesLoad,
  } from "../strength.js";
  import { formatElapsed } from "../timer.js";
  import { capitalised, count, displayTitle } from "../words.js";

  // `log` the session's StrengthLog, `onclose` puts the view away.
  let { session, log, onclose } = $props();
  const uid = $props.id();

  let all = $state(false);       // the sheet of every set
  let asked = $state(false);     // Log pressed without reps
  let amountBox = $state(null);
  let panel = $state(null);

  const { row, form, phase } = $derived(log);
  const item = $derived(row ? log.itemOf(row) : null);
  const field = $derived(row?.mode === "time" ? "seconds" : "reps");
  const correcting = $derived(!!row && row.status !== "pending");
  const ready = $derived(!!row && canRecord(row, form));
  const planned = $derived(row ? [strengthTargetLabel(row), takesLoad(row) ? strengthLoadLabel(row) : null, item.effort_label,
    item.tempo ? `Tempo ${item.tempo}` : null].filter(Boolean).join(" · ") : "");
  const suggested = $derived(!!row && !correcting && ready && !isAsPlanned(row, form) && log.typed?.key !== rowKey(row));
  /** The sets the last tap changed, and the one of them whose reps left are asked for. */
  const receipt = $derived((log.last ?? []).map(({ key }) => log.draft.rows.find((one) => rowKey(one) === key)).filter(Boolean));
  const askedRow = $derived.by(() => {
    const done = receipt.at(-1);
    return done && log.asked(done.block_index, done.item_index) === done ? done : null;
  });
  const exercises = $derived([...new Set(log.order.map((one) => exerciseKey(one.block_index, one.item_index)))]
    .map((key) => log.order.filter((one) => exerciseKey(one.block_index, one.item_index) === key)));
  /** The sets nothing was done on, an exercise each: the required ones first. */
  const undone = $derived(exercises.map((rows) => ({ rows, open: rows.filter((one) => ["pending", "skipped"].includes(one.status)) }))
    .filter(({ open }) => open.length).toSorted((a, b) => (a.rows[0].required === false) - (b.rows[0].required === false)));
  const { required, optional } = $derived(log.progress);
  const nothing = $derived(!log.draft.rows.some((one) => one.status !== "pending"));
  const timerError = $derived(interactions.writeErrors[`timer:${session.id}`] ?? null);
  const saveLine = $derived(log.saveState !== "error" ? null
    : strengthRefused(session.id) ? interactions.writeErrors[`strength:${session.id}`]
    : "Waiting to sync. Your sets are kept on this phone.");
  const restWords = $derived(formatElapsed(log.restLeft));

  // What was pressed can go with its phase; the focus then stays in the view, which reads its new heading.
  $effect(() => {
    void phase;
    void row;
    asked = false;
    tick().then(() => { if (panel && !panel.contains(document.activeElement)) panel.focus({ preventScroll: true }); });
  });

  function logSet() {
    if (log.log()) return;
    asked = true;
    flushSync();
    amountBox?.focus();
  }
  async function finish() {
    if (await log.finish()) onclose();
  }
  function leave() {
    if (log.timer) log.discardClock();
    if (!log.timer?.running) onclose();
  }
  function onkeydown(event) {
    event.stopPropagation();
    if (event.key === "Escape" && !event.isComposing && !event.defaultPrevented) {
      event.preventDefault();
      onclose();
    }
  }
</script>

{#snippet stepper(name, unit, down, up)}
  <div class="stepper">
    <label for="{uid}-{name}">{unit}</label>
    <div class="dial">
      <button type="button" aria-label={down} onclick={() => log.step(name, -1)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 12h12" /></svg></button>
      <!-- Its size inline: app.css holds a touch screen's fields at 16 px or more by holding them at 16. -->
      <input id="{uid}-{name}" class="tnum" style:font-size|important="var(--fs-figure)" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off"
             value={form[name] ?? ""} oninput={(event) => log.put(name, event.currentTarget.value)}
             onfocus={(event) => event.currentTarget.select()}
             aria-describedby={asked && name === field ? `${uid}-need` : undefined}
             {@attach (node) => { if (name === field) amountBox = node; }} />
      <button type="button" aria-label={up} onclick={() => log.step(name, 1)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 12h12M12 6v12" /></svg></button>
    </div>
  </div>
{/snippet}

{#snippet clockHint()}
  {#if log.forgotten}
    <p class="quiet">The clock ran on. The duration above ends at your last set.</p>
  {:else if log.timer?.running}
    <p class="quiet">{log.durationEdited ? "The duration above is yours to keep." : "The clock fills in the duration above."}</p>
  {/if}
{/snippet}

<!-- Touches stop here: the pull-to-refresh gesture listens on the window. -->
<div class="live" role="dialog" aria-modal="true" aria-labelledby="{uid}-title" tabindex="-1" bind:this={panel} {onkeydown}
     ontouchstart={(event) => event.stopPropagation()} {@attach (node) => trapFocus(node)} {@attach clearKeyboard}>
  <div class="column">
    <header>
      <div class="bar">
        <button type="button" class="icon" aria-label="Back to the session" onclick={onclose}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg></button>
        <h1 id="{uid}-title">{displayTitle(session.title)}</h1>
        <button type="button" class="word" onclick={() => { all = true; }}>All sets</button>
      </div>
      <p class="line tnum">
        <span>{setsLine(log.progress)}{besideLine(log.progress) ? ` · ${besideLine(log.progress)}` : ""}</span>
        {#if log.timer}<span role="timer" aria-label="Session clock">{formatElapsed(log.elapsed)}</span>{/if}
      </p>
      <span class="meter" aria-hidden="true"><span style="width: {(1 - required.pending / Math.max(1, required.planned)) * 100}%"></span></span>
    </header>

    <div class="body">
      {#if saveLine}<p class="notice" role="status">{saveLine}</p>{/if}
      {#if timerError}
        <p class="notice" role="alert">{timerError}
          {#if !log.timer}<button type="button" class="word" onclick={() => log.startClock()}>Start the clock</button>{/if}</p>
      {/if}

      {#if receipt.length}
        <section class="receipt" aria-label="Last set">
          <div class="said">
            <p>
              <strong class="tnum">{receipt.length > 1 ? `Skipped ${count(receipt.length, "set")}` : loggedLabel(receipt[0], log.valuesOf(receipt[0]))}</strong>
              <span>{log.itemOf(receipt[0]).title}{receipt.length > 1 ? "" : `, set ${receipt[0].set_index}`}</span>
            </p>
            <button type="button" class="word" onclick={() => log.undoLast()}>Undo</button>
          </div>
          {#if askedRow}
            <div class="left">
              <p>How many more reps could you have done?</p>
              <Scale values={REPS_LEFT} chosen={repsLeftOf(askedRow)} label="How many more reps could you have done?"
                     textOf={(n) => (n === REPS_LEFT.at(-1) ? `${n}+` : n)} onpick={(n) => log.pickLeft(askedRow, n)} />
            </div>
          {/if}
        </section>
      {/if}

      {#if phase === "rest"}
        <section class="rest">
          <h2>Rest</h2>
          <p class="count tnum" role="timer" aria-label="Rest left">{restWords}</p>
          <div class="nudge">
            <button type="button" aria-label="Rest 30 seconds less" onclick={() => log.changeRest(-30)}>−30 s</button>
            <button type="button" aria-label="Rest 30 seconds more" onclick={() => log.changeRest(30)}>+30 s</button>
          </div>
          <p class="next"><span>Next</span> <strong>{item.title}</strong>
            <span class="tnum">{log.setLine(row)} · {ready ? setLabel(row, form) : strengthTargetLabel(row)}</span></p>
        </section>
      {:else if phase === "set"}
        <section class="now">
          <h2>{item.title}</h2>
          <p class="which">{log.setLine(row)}{row.required === false ? " · optional" : ""}{correcting ? " · logged" : ""}</p>
          <p class="plan tnum">Plan: {planned}</p>
          {#if item.last}<p class="quiet tnum">Last time, {shortDate(item.last.date)}: {item.last.label}</p>{/if}
          {#if item.load_note}<p class="quiet">{capitalised(item.load_note)}</p>{/if}
          {#if item.cue}<p class="quiet">{item.cue}</p>{/if}
          {#if item.regression}<p class="quiet">If needed: {item.regression}</p>{/if}
          <div class="dials">
            {#if takesLoad(row)}{@render stepper("load", loadName(row), "Less load", "More load")}{/if}
            {@render stepper(field, amountUnit(row), row.mode === "time" ? "5 seconds less" : "One rep less", row.mode === "time" ? "5 seconds more" : "One rep more")}
          </div>
          {#if asked && !ready}<p class="need" id="{uid}-need" role="alert">How many {field} did you do?</p>
          {:else if suggested}<p class="quiet centre">A suggestion. Change it to what you did.</p>{/if}
        </section>
      {:else}
        <section class="review">
          <h2>{nothing ? "Nothing logged yet" : required.pending ? "Finish here?" : "All required sets done"}</h2>
          {#each undone as { rows, open } (rowKey(rows[0]))}
            <p class="gap"><strong>{log.itemOf(rows[0]).title}</strong>
              <span>{open.length === rows.length ? count(open.length, "set") : `${open.length} of ${count(rows.length, "set")}`}
                {open.every((one) => one.status === "skipped") ? "skipped" : "not done"}{rows[0].required === false ? ", optional" : ""}</span></p>
          {/each}
          {#if row}
            <Button variant="secondary" full chevron={false} onclick={() => log.goOn()}>
              {row.required === false && !required.pending && !optional.done ? `Start ${item.title.toLowerCase()}, optional` : `Go on with ${item.title.toLowerCase()}`}
            </Button>
          {/if}
          {#if !nothing}
            <div class="record">
              <ReportFields bind:duration={log.draft.duration_minutes} ondurationinput={() => log.durationTyped()} bind:effort={log.draft.rpe}
                            bind:feel={log.draft.feel} bind:notes={log.draft.notes} onedit={() => log.queueSave()} hint={clockHint} />
            </div>
          {/if}
        </section>
      {/if}
      <p class="sr" aria-live="polite">{phase === "rest" ? `Rest. Next: ${item.title}, ${log.setLine(row)}` : phase === "set" ? `${item.title}, ${log.setLine(row)}` : ""}</p>
    </div>

    <footer>
      {#if phase === "rest"}
        <Button variant="secondary" full onclick={() => log.skipRest()}>Skip rest</Button>
        <div class="others"></div>
      {:else if phase === "set"}
        <Button full chevron={false} onclick={logSet}>{!ready ? "Log set" : `${correcting ? "Save" : "Log"} ${setLabel(row, form)}`}</Button>
        <div class="others">
          {#if correcting}
            <button type="button" class="word" onclick={() => log.goTo()}>Leave it as it was</button>
            <button type="button" class="word" onclick={() => { log.undo(row); log.goTo(row); }}>Not done</button>
          {:else}
            <button type="button" class="word" onclick={() => log.skipHere()}>Skip set</button>
            {#if log.rowsOf(row).filter((one) => one.status === "pending").length > 1}
              <button type="button" class="word" onclick={() => log.skipHere(true)}>Skip exercise</button>
            {/if}
          {/if}
        </div>
      {:else if nothing}
        <Button variant="secondary" full chevron={false} onclick={leave}>Leave without logging</Button>
      {:else}
        <Button full chevron={false} busy={log.saveState === "saving"} onclick={finish}>Finish session</Button>
      {/if}
    </footer>
  </div>

  <Sheet bind:open={all} title="All sets" size="full">
    {#each exercises as rows (rowKey(rows[0]))}
      <section class="listed">
        <div class="head"><h3>{log.itemOf(rows[0]).title}{rows[0].required === false ? " · optional" : ""}</h3>
          <SetDots outcomes={rows.map(liveOutcome)} label={`${rows.filter((one) => one.status !== "pending").length} of ${rows.length} sets logged`} /></div>
        {#each rows as one (rowKey(one))}
          <button type="button" class="pick" class:current={one === row && phase !== "review"} onclick={() => { all = false; log.goTo(one); }}>
            <span>Set {one.set_index}</span>
            <span class="tnum" class:done={!["pending", "skipped"].includes(one.status)}>{one.status === "pending" ? "To do" : loggedLabel(one, log.valuesOf(one))}</span>
          </button>
        {/each}
      </section>
    {/each}
    {#snippet footer()}
      <div class="sheetfoot"><Button variant="secondary" full chevron={false} onclick={() => { all = false; log.reviewing = true; }}>Finish the session</Button></div>
    {/snippet}
  </Sheet>
</div>

<style>
  /* Over the page and its navigation (z-index 50), on the app's own ground. */
  .live { position: fixed; inset: 0 0 var(--sheet-lift, 0px); z-index: 60; background: var(--app-bg); color: var(--ink-1); outline: none; }
  .column { display: flex; flex-direction: column; height: 100%; width: min(100%, 35rem); margin: 0 auto;
            padding: env(safe-area-inset-top) 0 max(0px, calc(env(safe-area-inset-bottom) - var(--sheet-lift, 0px))); box-sizing: border-box; }
  header { flex: none; padding: var(--space-1) var(--space-2) 0; }
  .bar { display: flex; align-items: center; gap: var(--space-1); }
  h1 { flex: 1; min-width: 0; margin: 0; font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0);
       overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .icon { flex: none; width: 44px; height: 44px; padding: 0; border: 0; background: none; color: var(--ink-0); cursor: pointer;
          display: inline-grid; place-items: center; border-radius: var(--r-control); }
  svg { width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .word { flex: none; min-height: 44px; padding: 0 var(--space-3); border: 0; background: none; cursor: pointer; color: var(--ink-0);
          font: 600 var(--fs-ui) var(--font-ui); text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .line { display: flex; justify-content: space-between; gap: var(--space-3); margin: 0; padding: 0 var(--space-3) var(--space-2);
          font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); }
  .meter { display: block; height: 4px; margin: 0 var(--space-3); border-radius: var(--r-bar); background: var(--pending-bar); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--done); transition: width var(--dur-2) var(--ease); }

  .body { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; display: flex; flex-direction: column;
          gap: var(--space-4); padding: var(--space-4) var(--space-5); }
  p { margin: 0; }
  .notice { font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-1); }
  .quiet { font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); }
  .centre { text-align: center; }

  /* What was just logged, in the done colour, until the next set is. */
  .receipt { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-3) var(--space-2) var(--space-3) var(--space-4);
             border-radius: var(--r-card); background: var(--done-surface); }
  .said { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  .said p { display: flex; flex-direction: column; min-width: 0; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--done-ink); }
  .said strong { font: 700 var(--fs-lead)/1.3 var(--font-ui); }
  .left { display: flex; flex-direction: column; gap: var(--space-2); padding-right: var(--space-2); font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-1); }

  section h2 { margin: 0; font: 700 var(--fs-screen)/1.1 var(--font-display); font-stretch: var(--display-stretch);
               word-spacing: var(--display-word-space); color: var(--ink-0); overflow-wrap: anywhere; }
  .now { display: flex; flex-direction: column; gap: var(--space-1); }
  .which { font: 600 var(--fs-body)/1.4 var(--font-ui); color: var(--ink-1); }
  .plan { font: 500 var(--fs-ui)/1.45 var(--font-ui); color: var(--ink-1); }
  .dials { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-3); }
  .stepper label { display: block; margin-bottom: var(--space-1); font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); text-align: center; }
  /* The two dials are one control, whichever figure they turn. */
  .dial { display: grid; grid-template-columns: 64px minmax(0, 1fr) 64px; align-items: center; gap: var(--space-2); padding: var(--space-2);
          border-radius: var(--r-card); background: var(--surface); box-shadow: var(--shadow-card); }
  .dial button { height: 64px; border: 1.5px solid var(--border-control); border-radius: var(--r-inner); background: var(--surface);
                 color: var(--ink-0); cursor: pointer; display: inline-grid; place-items: center; touch-action: manipulation; }
  .dial button:active { background: var(--surface-2); }
  .dial input { box-sizing: border-box; width: 100%; height: 64px; border: 0; background: none; text-align: center; color: var(--ink-0);
                font: 700 var(--fs-figure)/1 var(--font-display); font-stretch: var(--display-stretch); border-radius: var(--r-inner); }
  .need { font: 600 var(--fs-small)/1.45 var(--font-ui); color: var(--warn); text-align: center; }

  .rest { display: flex; flex-direction: column; align-items: center; gap: var(--space-3); margin: auto 0; text-align: center; }
  .count { font: 700 clamp(72px, 26vw, 112px)/1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  .nudge { display: flex; gap: var(--space-3); }
  .nudge button { min-width: 88px; min-height: 48px; border: 1.5px solid var(--border-control); border-radius: var(--r-control);
                  background: var(--surface); color: var(--ink-0); font: 600 var(--fs-body) var(--font-ui); cursor: pointer; touch-action: manipulation; }
  .next { display: flex; flex-direction: column; gap: 2px; margin-top: var(--space-3); font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-2); }
  .next strong { font: 700 var(--fs-lead)/1.3 var(--font-ui); color: var(--ink-0); }

  .review { display: flex; flex-direction: column; gap: var(--space-3); }
  .gap { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0 var(--space-3); font: 500 var(--fs-ui)/1.45 var(--font-ui); color: var(--ink-2); }
  .gap strong { font-weight: 600; color: var(--ink-0); }
  .record { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4); border-radius: var(--r-card);
            background: var(--surface); box-shadow: var(--shadow-card); }

  footer { flex: none; display: flex; flex-direction: column; gap: var(--space-1); padding: var(--space-2) var(--space-5) var(--space-3); }
  .others { display: flex; justify-content: center; gap: var(--space-4); min-height: 44px; }

  .listed { padding: var(--space-3) var(--space-4) 0; }
  .head { display: flex; justify-content: space-between; align-items: center; gap: var(--space-3); }
  h3 { margin: 0; font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0); }
  .pick { display: flex; justify-content: space-between; align-items: center; width: 100%; min-height: 44px; padding: 0 var(--space-2);
          border: 0; border-bottom: 1px solid var(--divider); background: none; cursor: pointer; font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-2); }
  .pick.current { background: var(--surface-2); border-radius: var(--r-input); color: var(--ink-0); }
  .pick .done { color: var(--done-ink); font-weight: 600; }
  .sheetfoot { padding: var(--space-3) var(--space-4); }
  button:focus-visible, input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
</style>
