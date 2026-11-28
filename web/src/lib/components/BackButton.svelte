<script>
  // Back, from an opened screen to the one beneath it (m003 TASK-011): a 44 px target with its
  // chevron, in ink. The Session screen shows it in every state, its error and not-found included,
  // so a failed load never strands the athlete.
  let { onback } = $props();
</script>

<button class="back" type="button" onclick={() => onback?.()}>
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>Back
</button>

<style>
  .back { align-self: flex-start; display: inline-flex; align-items: center; gap: var(--space-1); min-height: 44px;
          margin: calc(-1 * var(--space-2)) 0 calc(-1 * var(--space-2)) calc(-1 * var(--space-2)); padding: 0 var(--space-3) 0 var(--space-1);
          border: none; border-radius: var(--r-control); background: none; cursor: pointer;
          font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); }
  .back svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .back:hover { background: var(--surface-2); }
  .back:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
</style>
