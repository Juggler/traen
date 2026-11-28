<script>
  // A work step's "expected" line (session stimulus W2b): what the step is predicted to
  // cost beside its authored target — expected HR, an approximate power or pace, an
  // expected RPE. It is a population prediction, never a target, and never reaches the
  // watch, so it reads as secondary: labelled "Expected" in words (never by colour
  // alone), quieter than the target chips, and announced as "Expected, not a target".
  // The words are the server's (plan_view.expected_step_view).
  let { expected } = $props();
  const uid = $props.id();
  let open = $state(false);
  const parts = $derived([expected?.hr, expected?.output, expected?.rpe].filter(Boolean));
</script>

{#if expected && parts.length}
  <span class="expected" role="group" aria-label={expected.label}>
    <span class="cap" aria-hidden="true">Expected</span>
    <span class="vals" aria-hidden="true">{parts.join(" · ")}</span>
    <button
      type="button"
      class="why"
      aria-expanded={open}
      aria-controls="{uid}-why"
      onclick={() => (open = !open)}
    >What is this?</button>
    {#if open}
      <span class="note" id="{uid}-why">
        A prediction from population tables, not a target: it is not sent to your watch.
        People differ, so read it as a guide{expected.hr ? "; heart rate is judged from minute 3" : ""}.
      </span>
    {/if}
  </span>
{/if}

<style>
  /* Secondary to the target: no chip, a dashed rule, the quieter ink, sentence case (m003 UX-002).
     ink-2 clears 4.5:1 on the card and the panel; the browser smoke checks it under both colour
     schemes. */
  .expected { flex: 1 1 100%; display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-1) var(--space-2);
              margin-top: var(--space-1); padding-top: var(--space-1); border-top: 1px dashed var(--border-2); min-width: 0; }
  .vals { font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; min-width: 0; }
  /* A 44 px target, its margins pulled in so the line stays one line tall. */
  .why { margin: calc(-1 * var(--space-3)) 0 calc(-1 * var(--space-3)) auto; min-height: 44px; padding: 0 var(--space-1);
         font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-0); background: none; border: 0;
         text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; cursor: pointer; }
  .why:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-tag); }
  .note { display: block; flex: 1 1 100%; margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
</style>
