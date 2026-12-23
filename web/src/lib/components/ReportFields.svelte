<script>
  import { flushSync } from "svelte";
  import Scale from "./Scale.svelte";
  // What a record asks after a session, on every sport: effort (1–10), feel (1–5) and notes, each
  // bound to its parent's draft; `onedit` runs on every change, and is where the parent queues its
  // autosave. The post-session record (SessionReportCard) holds the fields `disabled` until its
  // stored record lands. The strength log (StrengthSetTable) keeps the session's duration in the same
  // row (`duration`, shown when `ondurationinput` takes its edits) and says its clock between the
  // scores and the notes (`hint`). The rows are the parent's to space: each lays out its record
  // with its own gap.
  //
  // Effort and feel are picked, not typed, on the check-in's scale (Scale), effort's 1 to 10 on two
  // rows of five; a number field and a select asked for two keyboards after a session (the design
  // critic of 2026-12-02). Tapped again, the chosen answer clears.
  //
  // `watchEffort` and `watchFeel` (the post-session record passes the server's, D213) are marked as
  // the answer while the athlete has none of their own, and the row says so. Another answer picked
  // is the athlete's, and the row names what the watch said; tapped again it clears, and the
  // watch's is marked once more. Tapping the watch's answer changes nothing: copying it into the
  // record would log it twice.
  //
  // `settled`: both were already answered when the record was opened, so they read as one line with a way
  // to change them, and fifteen buttons do not stand between the athlete and the rest of the session.
  let {
    effort = $bindable(), feel = $bindable(), notes = $bindable(), onedit, disabled = false,
    duration = $bindable(), ondurationinput = null, hint = null, watchEffort = null, watchFeel = null,
    settled = false,
  } = $props();
  const EFFORT = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
  const FEEL = [1, 2, 3, 4, 5];
  const FEEL_WORDS = { 1: "Poor", 3: "Okay", 5: "Great" };
  const given = (value) => value !== "" && value != null;
  // The answer that counts: the athlete's own, else the watch's.
  const counts = (own, watch) => (given(own) ? Number(own) : watch);
  const effortShown = $derived(counts(effort, watchEffort));
  const feelShown = $derived(counts(feel, watchFeel));
  // Where the marked answer came from, said only when a watch answered.
  const FROM = "from your watch";
  const source = (own, watch) =>
    watch == null ? null : !given(own) ? FROM : Number(own) !== watch ? `your watch said ${watch}` : null;
  const effortSource = $derived(source(effort, watchEffort));
  const feelSource = $derived(source(feel, watchFeel));
  let changing = $state(false);
  let effortBox = $state(null);
  /** The buttons come back with the answer marked, and take the focus the pressed word had. */
  function change() {
    changing = true;
    flushSync();
    effortBox?.querySelector('[aria-pressed="true"], [aria-checked="true"]')?.focus();
  }
  const line = $derived(settled && !changing && effortShown != null && feelShown != null);
  function pick(own, watch, n) {
    if (given(own) && Number(own) === n) return "";
    if (!given(own) && watch === n) return own;
    return n;
  }
  function pickEffort(n) { const next = pick(effort, watchEffort, n); if (next === effort) return; effort = next; onedit?.(); }
  function pickFeel(n) { const next = pick(feel, watchFeel, n); if (next === feel) return; feel = next; onedit?.(); }
</script>

{#if ondurationinput}
  <label class="timed"><span>Duration</span><input type="number" min="1" max="600" inputmode="numeric" {disabled}
    bind:value={duration} oninput={ondurationinput} /><small>min</small></label>
{/if}
{#if line}
  <div class="answered">
    <p>Effort <b class="tnum">{effortShown}</b> of 10, feel <b class="tnum">{feelShown}</b> of 5{#if effortSource === FROM && feelSource === FROM}, from your watch{/if}</p>
    <button type="button" class="change" {disabled} onclick={change}>Change</button>
  </div>
{:else}
  <div class="pick" bind:this={effortBox}>
    <span class="name">Effort <small>1 to 10{#if effortSource}, {effortSource}{/if}</small></span>
    <Scale values={EFFORT} chosen={effortShown} label="Effort, 1 to 10" perRow={5} {disabled} onpick={pickEffort} />
  </div>
  <div class="pick">
    <span class="name">Feel{#if feelSource}{" "}<small>{feelSource}</small>{/if}</span>
    <Scale values={FEEL} chosen={feelShown} label="Feel, 1 poor to 5 great" perRow={5} words={FEEL_WORDS} {disabled}
           nameOf={(n) => (FEEL_WORDS[n] ? `${n}, ${FEEL_WORDS[n].toLowerCase()}` : `${n}`)} onpick={pickFeel} />
  </div>
{/if}
{@render hint?.()}
<label>
  <span>Notes</span>
  <textarea rows="2" {disabled} bind:value={notes} oninput={onedit}
            placeholder="Anything worth carrying into the next session?"></textarea>
</label>

<style>
  /* Sentence-case labels and 44 px fields in the control colour; a field waiting on its record is
     quiet (dashed, on the panel colour), not faded. */
  label, .pick { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  label > span, .name { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .name small { font: 500 var(--fs-caption) var(--font-ui); margin-left: var(--space-1); }
  input, textarea { font: 400 var(--fs-body) var(--font-ui); padding: 0 var(--space-3); min-height: 44px;
                            border: 1px solid var(--border-control); border-radius: var(--r-input);
                            background: var(--surface); color: var(--ink-0); }
  input::placeholder, textarea::placeholder { color: var(--ink-2); }
  input:focus-visible, textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  input:disabled, textarea:disabled { background: var(--surface-2); color: var(--ink-2); border-style: dashed; }
  /* As tall as its words, where the browser can: a note of four lines was read through two. */
  textarea { field-sizing: content; min-height: 72px; padding: var(--space-2) var(--space-3); resize: vertical; line-height: 1.45; }
  .answered { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px; }
  .answered p { margin: 0; font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .answered b { font-weight: 700; color: var(--ink-0); }
  .change { flex: 0 0 auto; min-height: 44px; padding: 0; background: none; border: none; cursor: pointer;
            font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .change:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  /* The duration's unit sits inside its field. */
  /* A two- or three-digit figure: the field is as wide as it needs, not the card's width. */
  .timed { position: relative; max-width: 160px; }
  .timed small { position: absolute; right: var(--space-3); bottom: 13px; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
</style>
