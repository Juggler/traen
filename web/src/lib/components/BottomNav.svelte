<script>
  // Plan (a flag) sits between Calendar and Stats, shown only when the athlete has a plan above the
  // sessions (`withPlan`; P3-SPEC decision 1).
  import { NAV_ICON } from "../navIcons.js";
  import { PAGES } from "../routes.js";

  let { active, onselect, withPlan = false } = $props();
  const tabs = $derived(PAGES.filter((t) => t.id !== "plan" || withPlan).map((t) => ({ ...t, d: NAV_ICON[t.id] })));
</script>

<nav class="bnav">
  {#each tabs as t (t.id)}
    <button
      class="tab"
      class:on={t.id === active}
      onclick={() => onselect(t.id)}
      aria-label={t.label}
      aria-current={t.id === active ? "page" : undefined}
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d={t.d} />
      </svg>
      <span class="lbl">{t.label}</span>
    </button>
  {/each}
</nav>

<style>
  .bnav { display: none; }
  /* On the spacing scale: 8 px above the icon and below the label, 4 px between them. */
  .tab { position: relative; flex: 1; display: flex; flex-direction: column; align-items: center; gap: var(--space-1); min-height: 52px;
         background: none; border: none; padding: var(--space-2) 0; color: var(--ink-3); cursor: pointer; }
  .tab svg { width: 22px; height: 22px; }
  .tab .lbl { font: 600 var(--fs-caption) var(--font-ui); letter-spacing: 0.01em; }
  /* Selected: the current page's ink and bold, and a short bar of the accent above it, so colour is never the
     only sign (UX-001, UX-014). */
  .tab.on { color: var(--nav-current-ink); }
  .tab.on .lbl { font-weight: 700; }
  .tab.on::before { content: ""; position: absolute; top: 0; left: 50%; width: 28px; height: 3px; margin-left: -14px;
                    border-radius: 0 0 3px 3px; background: var(--accent); }
  .tab:focus-visible { outline: 2px solid var(--accent); outline-offset: -3px; border-radius: 8px; }
  @media (max-width: 720px) {
    .bnav {
      display: flex; position: fixed; left: 0; right: 0; bottom: 0; z-index: 50;
      background: var(--sidebar); border-top: 1px solid var(--border-1);
      padding:
        0
        env(safe-area-inset-right)
        max(2px, env(safe-area-inset-bottom))
        env(safe-area-inset-left);
    }
  }
</style>
