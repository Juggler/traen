<script>
  // A session's state as a shape (m003 UX-009, UX-014): always beside its word, never colour alone.
  // done: a filled circle with a tick; partial: a half-filled circle; modified: a tick in a ring;
  // missed: a cross in a ring; todo: a dark ring (today, still to do); planned: a quiet ring.
  let { mark = "planned" } = $props();
</script>

<svg class="mark {mark}" viewBox="0 0 16 16" aria-hidden="true">
  {#if mark === "done"}
    <circle class="fill" cx="8" cy="8" r="7" /><path class="tick" d="M4.8 8.3l2.2 2.2 4.2-4.6" />
  {:else if mark === "partial"}
    <circle class="ring" cx="8" cy="8" r="6.25" /><path class="half" d="M8 1.75a6.25 6.25 0 0 1 0 12.5z" />
  {:else if mark === "modified"}
    <circle class="ring" cx="8" cy="8" r="6.25" /><path class="stroke" d="M5 8.3l2 2 4-4.4" />
  {:else if mark === "missed"}
    <circle class="ring" cx="8" cy="8" r="6.25" /><path class="stroke" d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8" />
  {:else}
    <circle class="ring" cx="8" cy="8" r="6.25" />
  {/if}
</svg>

<style>
  .mark { width: 16px; height: 16px; flex: 0 0 auto; fill: none; stroke-linecap: round; stroke-linejoin: round; }
  .ring { stroke-width: 1.5; }
  .stroke, .tick { stroke-width: 1.8; }
  .done .fill { fill: var(--done); }
  .done .tick { stroke: var(--surface); }
  .partial .ring, .modified .ring, .modified .stroke { stroke: var(--partial); }
  .partial .half { fill: var(--partial); }
  .missed .ring, .missed .stroke { stroke: var(--missed); }
  .todo .ring { stroke: var(--ink-0); stroke-width: 2; }
  .planned .ring { stroke: var(--border-control); }
</style>
