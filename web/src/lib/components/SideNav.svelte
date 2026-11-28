<script>
  // Plan between Calendar and Stats, shown only with a plan above the sessions (`withPlan`).
  import { PAGES } from "../routes.js";

  let { active = "stats", onselect, withPlan = false } = $props();
  const modes = $derived(PAGES.filter((m) => m.id !== "plan" || withPlan));
</script>

<nav class="side">
  <div class="brand">TRAEN</div>
  <div class="cap modes-h">Modes</div>
  {#each modes as m (m.id)}
    <button class="mode" class:active={m.id === active} aria-current={m.id === active ? "page" : undefined}
            onclick={() => onselect(m.id)}>{m.label}</button>
  {/each}
</nav>

<style>
  /* Sizes and spaces from the tokens' scale (ARCH-001); the 44 px row is a target, not the scale. */
  .side { width: 232px; background: var(--sidebar); border-right: 1px solid var(--border-1);
          padding: var(--space-5) var(--space-3); display: flex; flex-direction: column; gap: var(--space-1); }
  /* The wordmark: the display face, uppercase (UX-002), at the size of the screen title beside it. */
  .brand { font: 700 var(--fs-title)/1 var(--font-display); font-stretch: var(--display-stretch); letter-spacing: 0.01em;
           text-transform: uppercase; color: var(--ink-0); margin: 0 var(--space-3) var(--space-5); }
  .modes-h { margin: var(--space-2) var(--space-3); }
  .mode { text-align: left; background: none; border: none; border-radius: var(--r-input); padding: var(--space-2) var(--space-3);
          min-height: 44px; font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-2); cursor: pointer; }
  .mode:hover { background: var(--surface-2); color: var(--ink-0); }
  .mode.active { background: var(--surface-2); color: var(--ink-0); font-weight: 700; }
  .mode.active::before { content: ""; display: inline-block; width: 6px; height: 6px; border-radius: 50%;
                         background: var(--accent); margin-right: var(--space-2); vertical-align: 2px; }
  .mode:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (max-width: 720px) { .side { display: none; } }
</style>
