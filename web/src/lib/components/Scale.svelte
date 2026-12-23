<script>
  // One scale of answers, the same on every screen: the check-in's 0 to 10 (Inbox) and the
  // post-session record's effort and feel (ReportFields) and its hardest part (HardestPart). Each answer is at least 44 x 44 px (WCAG
  // 2.5.5) on a grid of six columns of at most 64 px, so an answer is one size wherever it is asked:
  // the check-in's 0 to 5 then 6 to 10 (the owner, 2026-12-02), and with `perRow` 5 effort's 1 to 5
  // then 6 to 10, feel's 1 to 5 in the same columns. A chosen answer is marked by the accent's edge
  // and tint, a bold numeral and `aria-pressed`. The design audit of 2026-12-03 found the two scales built apart:
  // five wide answers a row against six, a 1 px edge against 1.5 px.
  //
  // `chosen` is the marked answer (a number, or null). `disabled` holds the whole scale (a record not
  // yet loaded); `busy` draws it held while an answer is sent, still focusable (UX-014), and the parent ignores a
  // tap meanwhile. `words` puts
  // a word under some answers (feel's Poor, Okay, Great), each centred under its answer; `nameOf`
  // names an answer for a screen reader. An answer that is a word (`textOf`) stands `wide`: four to
  // a row, with room for it.
  let { values, chosen = null, label, perRow = 6, disabled = false, busy = false, words = null, nameOf = null,
        textOf = (n) => n, wide = false, onpick } = $props();
</script>

<div class="scale" class:five={perRow === 5} class:wide role="group" aria-label={label}>
  {#each values as n (n)}
    <button type="button" class="sbtn tnum" class:selected={chosen === n} aria-pressed={chosen === n}
            aria-disabled={busy ? "true" : undefined} aria-label={nameOf?.(n)} {disabled}
            onclick={() => onpick?.(n)}>{textOf(n)}</button>
  {/each}
</div>
{#if words}
  <div class="scale ends" class:five={perRow === 5} aria-hidden="true">
    {#each values as n (n)}<span>{words[n] ?? ""}</span>{/each}
  </div>
{/if}

<style>
  /* Six columns with 8 px gaps take 304 px, which a card holds from a 384 px phone; below that the gaps
     close to 4 px, so a 375 px phone still gives each answer 45 px. */
  .scale { display: grid; grid-template-columns: repeat(6, minmax(0, 64px)); gap: var(--space-2); }
  @media (max-width: 383px) { .scale { column-gap: var(--space-1); } }
  .wide { grid-template-columns: repeat(4, minmax(0, 88px)); }
  /* Five a row: the sixth answer starts the next row, in the first column. */
  .five > :nth-child(5n + 1) { grid-column: 1; }
  .sbtn { min-width: 0; min-height: 44px; padding: 0; border: 1.5px solid var(--border-control); border-radius: var(--r-input);
          background: var(--surface); color: var(--ink-0); font: 600 var(--fs-ui) var(--font-ui); cursor: pointer;
          transition: background-color var(--dur-1) var(--ease), border-color var(--dur-1) var(--ease); }
  .sbtn:hover { background: var(--surface-2); }
  .sbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* Chosen: the accent's thicker edge and tint, and a bold numeral, a cue that is not colour alone (the
     accent and the control edge are alike in greyscale; the design critic of 2026-12-03). */
  .sbtn.selected { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); background: var(--accent-chip-bg);
                   color: var(--ink-0); font-weight: 700; }
  /* Held, an answer is quiet, not faded or dashed (DESIGN.md, "Disabled buttons"). */
  .sbtn:disabled, .sbtn[aria-disabled="true"] { background: var(--surface-2); color: var(--ink-3); border-color: transparent; cursor: default; }
  .ends { row-gap: 0; text-align: center;
          font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
</style>
