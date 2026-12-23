<script>
  // Type what you swam, press Send.
  //
  // The press is a JOB on the server: it answers at once and the parse runs
  // off the request's back, so the box shows where the reading stands and the
  // athlete is free to leave — a reload, another device, a phone that slept in
  // the locker all find the same job and pick it up. The gate decides whether
  // that press finishes the job: a clean parse is recorded without another
  // press, anything it wants to ask about comes back as a draft and waits.
  //
  // The athlete's words are never lost. They stay in the box while the model
  // reads them, come back into it after a reload or a cancel, and are handed
  // back with a reason when the reading fails — rewording is one edit away.
  //
  // Individual numbers are not editable, and that is deliberate: the text is
  // stored verbatim and the structure is its parse, so an edited number that
  // contradicts the sentence would be frozen into a payload `retransform`
  // replays forever with no honest way to show which one was meant. A wrong
  // number is fixed by rewording and sending again.
  import { untrack } from "svelte";
  import Button from "./Button.svelte";
  import SwimReportTable from "./SwimReportTable.svelte";
  import { hms } from "../durations.js";
  import {
    interactions, submitSwimReport, confirmSwimReport, dropSwimJob, resumeSwimJob,
  } from "../interactions.svelte.js";

  // `primary`: Send is the screen's one primary action (a planned swim, m003 TASK-011); otherwise
  // it is secondary, as on a swim already marked done, whose report upgrades the mark in place. Its
  // label is the heading of the card it finishes the swim in (SessionDetail), with marking it done
  // without the sets under it. Send is never drawn disabled: a grey Send read as broken to every
  // reviewer (UI review 2026-12-02), so it stays ready and, pressed with the box empty, says what it
  // needs and puts the cursor there (DESIGN.md, "Disabled buttons"). `title` names the box at rest.
  let { session, primary = false, title = "Log what you swam" } = $props();
  let text = $state("");
  let box = $state(null);
  let askedForText = $state(false);
  // set order → chosen option string. Held here, not in the table, so answering
  // the second question does not discard the answer to the first.
  let selected = $state({});
  let now = $state(Date.now());

  const job = $derived(interactions.swimJobs[session.id] ?? null);
  const working = $derived(job?.status === "queued" || job?.status === "running");
  const draft = $derived(job?.status === "draft" ? job : null);
  const failure = $derived(job?.status === "failed" ? job : null);
  const sending = $derived(interactions.swimSending[session.id] === true);
  const requestError = $derived(interactions.swimErrors[session.id] ?? null);
  const reconnecting = $derived(interactions.swimPollTrouble[session.id] === true);
  const blocked = $derived(
    (draft?.gate?.flags ?? []).some((f) => f.severity === "blocking"),
  );
  const questions = $derived(
    (draft?.gate?.flags ?? []).filter((f) => f.severity === "ask" && f.options?.length),
  );
  // A set holds one answer (a reading of the whole set), so a set asked about twice has its
  // second question answered only by one of that question's own readings.
  const unanswered = $derived(
    questions.filter((f) => !f.options.includes(selected[f.set_order])).length,
  );

  // Pick up a parse started before a reload (or elsewhere). The call is
  // untracked: its synchronous prefix reads the store this effect would
  // otherwise subscribe to, and re-running it on every job change would ask
  // the server again on every poll.
  $effect(() => {
    const id = session.id;
    untrack(() => resumeSwimJob(id));
  });

  // The athlete's words come back into an empty box — after a reload while
  // the model is still reading them, and after a failure, so the rewording
  // starts from what they wrote rather than from nothing.
  $effect(() => {
    const j = job;
    if (j && (working || failure) && untrack(() => text) === "") text = j.text;
  });

  // The clock only runs while a parse does.
  $effect(() => {
    if (!working) return;
    now = Date.now();
    const tick = setInterval(() => { now = Date.now(); }, 1000);
    return () => clearInterval(tick);
  });

  const elapsed = $derived.by(() => {
    if (!working || !job) return 0;
    const since = Date.parse(job.started_at ?? job.created_at ?? "");
    return Number.isFinite(since) ? Math.max(0, Math.floor((now - since) / 1000)) : 0;
  });

  // One line that says where the reading stands. Reads counted, not
  // percentages: three independent reads of the same notes is what the parse
  // is, and "2 of 3" is the truth of it.
  const stage = $derived.by(() => {
    if (!job) return "";
    if (job.status === "queued") return job.attempts > 0 ? "Trying again shortly" : "Waiting to start";
    const done = job.progress?.done ?? 0;
    const total = job.progress?.total ?? 0;
    if (total > 0) return done >= total ? "Checking the reading" : `Reading it · ${done} of ${total} reads done`;
    return job.attempts > 1 ? "Reading it again" : "Reading it";
  });

  function choose(setOrder, option) {
    // New object so Svelte sees the change; toggling the chosen chip clears it.
    selected = selected[setOrder] === option
      ? Object.fromEntries(Object.entries(selected).filter(([k]) => +k !== setOrder))
      : { ...selected, [setOrder]: option };
  }

  async function send() {
    const t = text.trim();
    if (!t) { askedForText = true; box?.focus(); return; }
    if (sending || working) return;
    selected = {};  // a new parse invalidates answers to the old one's questions
    const result = await submitSwimReport(session.id, t);
    if (result?.status === "written") text = "";
  }

  async function keep() {
    if (!draft || sending) return;
    const result = await confirmSwimReport(session.id, draft.report, selected);
    if (result?.written) { text = ""; selected = {}; }
  }

  // Cancel, Discard and Dismiss are one action on the server (drop the job);
  // the words stay in the box in every case.
  function drop() {
    selected = {};
    dropSwimJob(session.id);
  }
</script>

<div class="composer">
  {#if draft}
    <SwimReportTable
      report={draft.report}
      flags={draft.gate?.flags ?? []}
      swumSeconds={draft.gate?.swum_seconds}
      estimatedTss={draft.gate?.estimated_tss}
      state="draft"
      {selected}
      onchoose={choose}
    />
    <div class="actions">
      {#if blocked}
        <p class="hint">Reword the line above and send it again.</p>
      {:else}
        <button class="keep" onclick={keep} disabled={sending}>
          {sending ? "Recording…" : "Keep it"}
        </button>
        {#if unanswered}
          <!-- Answering is optional: leaving a question alone keeps the reading
               already shown, which is the one the samples agreed on most. -->
          <span class="hint">
            {unanswered} left unanswered: those keep the reading shown above.
          </span>
        {/if}
      {/if}
      <button class="discard" onclick={drop} disabled={sending}>Discard</button>
    </div>
  {/if}

  <h2 class="h">
    <label class="lbl" for="swim-{session.id}">
      {draft ? "Try again" : failure ? "Fix it and send again" : title}
    </label>
  </h2>
  <textarea
    class="cinput"
    id="swim-{session.id}"
    name="swim-report"
    rows="3"
    bind:value={text}
    bind:this={box}
    aria-describedby={askedForText && !text.trim() ? `swim-${session.id}-need` : undefined}
    disabled={sending || working}
    placeholder="Sets, times and send-offs, however you wrote them down"
  ></textarea>

  {#if working}
    <div class="working" role="status" aria-live="polite">
      <span class="pulse" aria-hidden="true"></span>
      <span class="stage">{stage}</span>
      <span class="tnum clock">{hms(elapsed)}</span>
      {#if reconnecting}<span class="reconnect">reconnecting…</span>{/if}
      <button class="discard" onclick={drop} disabled={sending}>Cancel</button>
    </div>
    <!-- Said once, plainly: the wait is real, and leaving costs nothing. -->
    <p class="hint">
      Usually a minute or two. You can leave this page; it will be here when you come back.
    </p>
  {:else}
    <div class="row">
      <!-- The shared Button, always ready: pressed with the box empty, it says what it needs. -->
      <div class="sendwrap">
        <Button variant={primary ? "primary" : "secondary"} full chevron={false} onclick={send} busy={sending}>
          {sending ? "Sending…" : failure ? "Send again" : "Send"}
        </Button>
        {#if askedForText && !text.trim()}
          <p class="need" id="swim-{session.id}-need" role="alert">Write what you swam first.</p>
        {/if}
      </div>
      {#if failure}
        <span class="err">{failure.error}</span>
        <button class="discard" onclick={drop} disabled={sending}>Dismiss</button>
      {:else if requestError}
        <span class="err">{requestError}</span>
      {/if}
    </div>
  {/if}
</div>

<style>
  /* m003 TASK-011: on a planned swim Send is the screen's one primary action (the shared Button);
     Keep it is secondary (outlined in the control colour) and Discard the quiet text action; each
     is at least 44 px tall. */
  .composer { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  /* The card's heading, as "Session structure" is. */
  .h { margin: 0 0 var(--space-1); }
  .lbl { font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .cinput { resize: vertical; min-height: 88px; padding: var(--space-2) var(--space-3); background: var(--surface);
            border: 1px solid var(--border-control); border-radius: var(--r-input);
            font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); }
  .cinput::placeholder { color: var(--ink-2); }
  .cinput:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .need { margin: var(--space-1) 0 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-1); }
  .cinput:disabled { background: var(--surface-2); color: var(--ink-1); }
  .row { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
  .sendwrap { display: flex; flex-direction: column; flex: 1 1 100%; }
  .keep { min-height: 44px; padding: 0 var(--space-5); background: var(--surface); color: var(--ink-0);
                 border: 1.5px solid var(--border-control); border-radius: var(--r-control);
                 font: 600 var(--fs-body) var(--font-ui); cursor: pointer; }
  .keep:hover:not(:disabled) { background: var(--surface-2); }
  /* Disabled: a flat panel, never dashed (Button). */
  .keep:disabled { color: var(--ink-3); border-color: transparent; background: var(--surface-2); cursor: default; }
  .keep:focus-visible, .discard:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .actions { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
  .discard { min-height: 44px; padding: 0 var(--space-2); background: none; border: none; cursor: pointer;
             font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline;
             text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .discard:disabled { color: var(--ink-3); cursor: default; }
  .hint { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .err { font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--missed); }
  /* The working line: a still amber dot (amber means "keep an eye on it"), the stage in words,
     the ticking clock in tabular figures; nothing pulses (UX-015). */
  .working { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; min-height: 44px;
             font: 500 var(--fs-small) var(--font-ui); color: var(--ink-1); }
  .pulse { width: 8px; height: 8px; border-radius: 50%; background: var(--warn); }
  .clock { color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .reconnect { color: var(--ink-2); font-style: italic; }
</style>
