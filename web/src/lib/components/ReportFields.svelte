<script>
  // What a record asks after a session, on every sport: effort (1–10), feel (1–5) and notes, each
  // bound to its parent's draft; `onedit` runs on every change, and is where the parent queues its
  // autosave. The post-session record (SessionReportCard) holds the fields `disabled` until its
  // stored record lands. The strength log (StrengthSetTable) keeps the session's duration in the same
  // row (`duration`, shown when `ondurationinput` takes its edits) and says its clock between the
  // scores and the notes (`hint`). The three rows are the parent's to space: each lays out its record
  // with its own gap.
  let {
    effort = $bindable(), feel = $bindable(), notes = $bindable(), onedit, disabled = false,
    duration = $bindable(), ondurationinput = null, hint = null,
  } = $props();
</script>

<div class="scores">
  {#if ondurationinput}
    <label class="timed"><span>Duration</span><input type="number" min="1" max="600" inputmode="numeric" {disabled}
      bind:value={duration} oninput={ondurationinput} /><small>min</small></label>
  {/if}
  <label><span>Effort</span><input type="number" min="1" max="10" inputmode="numeric" placeholder="1–10" {disabled}
    bind:value={effort} oninput={onedit} /></label>
  <label>
    <span>Feel</span>
    <select {disabled} bind:value={feel} onchange={onedit}>
      <option value="">Not rated</option>
      <option value="1">1 · Poor</option>
      <option value="2">2</option>
      <option value="3">3 · Okay</option>
      <option value="4">4</option>
      <option value="5">5 · Great</option>
    </select>
  </label>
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
  .scores { display: flex; flex-wrap: wrap; gap: var(--space-3); }
  .scores label { flex: 1 1 120px; }
  label { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  label > span { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  input, select, textarea { font: 400 var(--fs-body) var(--font-ui); padding: 0 var(--space-3); min-height: 44px;
                            border: 1px solid var(--border-control); border-radius: var(--r-input);
                            background: var(--surface); color: var(--ink-0); }
  input::placeholder, textarea::placeholder { color: var(--ink-2); }
  input:focus-visible, select:focus-visible, textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  input:disabled, select:disabled, textarea:disabled { background: var(--surface-2); color: var(--ink-2); border-style: dashed; }
  textarea { min-height: 72px; padding: var(--space-2) var(--space-3); resize: vertical; line-height: 1.45; }
  /* The duration's unit sits inside its field. */
  .timed { position: relative; }
  .timed small { position: absolute; right: var(--space-3); bottom: 13px; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
</style>
