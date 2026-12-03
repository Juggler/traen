<script>
  // The parts of one screen, one tab bar wherever a screen has parts: the activity's recorded data
  // (Overview, Charts, Laps…) and the Profile's sections. Each tab is a word, left aligned and as wide
  // as itself; the shown one is in ink and bold over the accent's underline (DESIGN.md: the accent
  // marks a selection). The design audit of 2026-12-03 found two bars: the Profile's halves of the
  // width with a grey hover fill, the activity's words. A tab bar is for parts; a view of the same
  // figures (a range, a sport, an axis) is the segmented control.
  //
  // `current` is the aria-current a shown tab carries: "page" where the tab is its own address (the
  // Profile's sections), "true" where it is a part of one page.
  let { tabs, active, onselect, label, current = "true" } = $props();
</script>

<nav class="tabs" aria-label={label}>
  {#each tabs as t (t.id)}
    <button type="button" class="tab" class:on={active === t.id} aria-current={active === t.id ? current : undefined}
            onclick={() => onselect?.(t.id)}>{t.label}</button>
  {/each}
</nav>

<style>
  /* The hairline is an inset shadow, under the tabs: a border on a scrolling bar, with the tab pulled over
     it, clipped the underline to 1 px, which read as black (the design audit of 2026-12-03). The
     underline is drawn inside the tab, so the bar never cuts it. */
  .tabs { display: flex; gap: var(--space-1); overflow-x: auto; box-shadow: inset 0 -1px 0 var(--divider); scrollbar-width: none; }
  .tabs::-webkit-scrollbar { display: none; }
  .tab { position: relative; flex: 0 0 auto; min-height: 44px; background: none; border: none; cursor: pointer;
         padding: var(--space-2) var(--space-3); font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .tab:first-child { padding-left: 0; }
  .tab:hover { color: var(--ink-1); }
  .tab.on { color: var(--ink-0); font-weight: 700; }
  /* The underline is as wide as the word, not its padding (the first tab has none on its left). */
  .tab.on::after { content: ""; position: absolute; left: var(--space-3); right: var(--space-3); bottom: 0; height: 2px;
                   background: var(--accent); }
  .tab.on:first-child::after { left: 0; }
  .tab:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
</style>
