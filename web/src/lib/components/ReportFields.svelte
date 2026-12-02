<script>
  // What a record asks after a session, on every sport: effort (1–10), feel (1–5) and notes, each
  // bound to its parent's draft; `onedit` runs on every change, and is where the parent queues its
  // autosave. The post-session record (SessionReportCard) holds the fields `disabled` until its
  // stored record lands. The strength log (StrengthSetTable) keeps the session's duration in the same
  // row (`duration`, shown when `ondurationinput` takes its edits) and says its clock between the
  // scores and the notes (`hint`). The rows are the parent's to space: each lays out its record
  // with its own gap.
  //
  // Effort and feel are picked, not typed: a row of 44 px answers each, as the check-in's 0 to 10 is
  // (Inbox; the owner, 2026-12-02), effort's 1 to 10 on two rows of five; a number field and a select
  // asked for two keyboards after a session (the design critic of 2026-12-02). The chosen answer is
  // marked by the accent's edge and tint; tapped again, it clears.
  let {
    effort = $bindable(), feel = $bindable(), notes = $bindable(), onedit, disabled = false,
    duration = $bindable(), ondurationinput = null, hint = null,
  } = $props();
  const EFFORT = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
  const FEEL = [[1, "Poor"], [2, ""], [3, "Okay"], [4, ""], [5, "Great"]];
  const picked = (value, n) => value !== "" && value != null && Number(value) === n;
  function pickEffort(n) { effort = picked(effort, n) ? "" : n; onedit?.(); }
  function pickFeel(n) { feel = picked(feel, n) ? "" : n; onedit?.(); }
</script>

{#if ondurationinput}
  <label class="timed"><span>Duration</span><input type="number" min="1" max="600" inputmode="numeric" {disabled}
    bind:value={duration} oninput={ondurationinput} /><small>min</small></label>
{/if}
<div class="pick">
  <span class="name">Effort <small>1 to 10</small></span>
  <div class="scale effort" role="group" aria-label="Effort, 1 to 10">
    {#each EFFORT as n (n)}
      <button type="button" class="sbtn tnum" class:selected={picked(effort, n)} aria-pressed={picked(effort, n)}
              {disabled} onclick={() => pickEffort(n)}>{n}</button>
    {/each}
  </div>
</div>
<div class="pick">
  <span class="name">Feel</span>
  <div class="scale feel" role="group" aria-label="Feel, 1 poor to 5 great">
    {#each FEEL as [n, word] (n)}
      <button type="button" class="sbtn tnum" class:selected={picked(feel, n)} aria-pressed={picked(feel, n)}
              aria-label={word ? `${n}, ${word.toLowerCase()}` : `${n}`} {disabled} onclick={() => pickFeel(n)}>{n}</button>
    {/each}
  </div>
  <div class="scale ends" aria-hidden="true">{#each FEEL as [n, word] (n)}<span>{word}</span>{/each}</div>
</div>
{@render hint?.()}
<label>
  <span>Notes</span>
  <textarea rows="2" {disabled} bind:value={notes} oninput={onedit}
            placeholder="Anything worth carrying into the next session?"></textarea>
</label>

<style>
  /* Sentence-case labels and 44 px fields in the control colour; a field waiting on its record is
     quiet (dashed, on the panel colour), not faded. */
  label, .pick { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  label > span, .name { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .name small { font-weight: 500; margin-left: var(--space-1); }
  /* Five answers a row, each at least 44 x 44 px (WCAG 2.5.5): a card at 390 px gives each 58 px. */
  .scale { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: var(--space-2); }
  .sbtn { min-width: 0; min-height: 44px; padding: 0; border: 1px solid var(--border-control); border-radius: var(--r-input);
          background: var(--surface); color: var(--ink-0); font: 600 var(--fs-ui) var(--font-ui); cursor: pointer;
          transition: background-color var(--dur-1) var(--ease), border-color var(--dur-1) var(--ease); }
  /* Feel's words under its ends and middle, each centred under its answer. */
  .ends { row-gap: 0; text-align: center; font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .sbtn:hover { background: var(--surface-2); }
  .sbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .sbtn.selected { border-color: var(--accent); background: var(--accent-chip-bg); }
  /* Waiting on its record, an answer is quiet, not dashed (ui-ux.md, "Disabled buttons"), as the check-in's are. */
  .sbtn:disabled { background: var(--surface-2); color: var(--ink-3); border-color: transparent; cursor: default; }
  input, textarea { font: 400 var(--fs-body) var(--font-ui); padding: 0 var(--space-3); min-height: 44px;
                            border: 1px solid var(--border-control); border-radius: var(--r-input);
                            background: var(--surface); color: var(--ink-0); }
  input::placeholder, textarea::placeholder { color: var(--ink-2); }
  input:focus-visible, textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  input:disabled, textarea:disabled { background: var(--surface-2); color: var(--ink-2); border-style: dashed; }
  textarea { min-height: 72px; padding: var(--space-2) var(--space-3); resize: vertical; line-height: 1.45; }
  /* The duration's unit sits inside its field. */
  .timed { position: relative; }
  .timed small { position: absolute; right: var(--space-3); bottom: 13px; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
</style>
