<script>
  // The desktop's navigation (DESIGN.md, "Desktop"): the wordmark, then each page as its glyph and its
  // name, the phone tab bar's glyphs (navIcons.js). The page you are on is a raised row in bold, its glyph
  // given over to the accent's dot, so the mark never rests on colour alone. Plan between Calendar and
  // Stats, shown only with a plan above the sessions (`withPlan`). `footer` holds what stays at the foot.
  import { NAV_ICON } from "../navIcons.js";
  import { PAGES } from "../routes.js";

  let { active = "stats", onselect, withPlan = false, footer = null } = $props();
  const modes = $derived(PAGES.filter((m) => m.id !== "plan" || withPlan));
</script>

<nav class="side" aria-label="Pages">
  <div class="brand">TRAEN</div>
  {#each modes as m (m.id)}
    {@const on = m.id === active}
    <button class="mode" class:active={on} aria-current={on ? "page" : undefined} onclick={() => onselect(m.id)}>
      <span class="glyph" aria-hidden="true">
        {#if on}<span class="dot"></span>{:else}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"
               stroke-linejoin="round"><path d={NAV_ICON[m.id]} /></svg>
        {/if}
      </span>
      <span>{m.label}</span>
    </button>
  {/each}
  {#if footer}<div class="foot">{@render footer()}</div>{/if}
</nav>

<style>
  /* Sizes and spaces from the tokens' scale (ARCH-001); the 44 px row is a target, not the scale. */
  .side { width: 232px; flex: 0 0 auto; background: var(--sidebar); border-right: 1px solid var(--border-1);
          padding: var(--space-5) var(--space-3); display: flex; flex-direction: column; gap: var(--space-1); }
  /* The wordmark: the display face, uppercase (UX-002), at the size of the screen title beside it. */
  .brand { font: 700 var(--fs-title)/1 var(--font-display); font-stretch: var(--display-stretch); letter-spacing: 0.01em;
           text-transform: uppercase; color: var(--ink-0); margin: 0 var(--space-3) var(--space-5); }
  .mode { display: flex; align-items: center; gap: var(--space-3); text-align: left; background: none; border: none;
          border-radius: var(--r-input); padding: var(--space-2) var(--space-3); min-height: 44px;
          font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-2); cursor: pointer; }
  .glyph { flex: 0 0 auto; width: 20px; height: 20px; display: grid; place-items: center; }
  .glyph svg { width: 20px; height: 20px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); }
  .mode:hover { background: var(--surface-2); color: var(--ink-0); }
  .mode.active { background: var(--surface-2); color: var(--ink-0); font-weight: 700; }
  .mode:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .foot { margin-top: auto; display: flex; flex-direction: column; gap: var(--space-2); padding-top: var(--space-4); }
  @media (max-width: 720px) { .side { display: none; } }
</style>
