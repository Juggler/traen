<script>
  // The control of a fold (a disclosure): its words, and a chevron that turns over as it opens. The
  // parent holds `open`, hides the region `controls` names while it is shut, and flips `open` in
  // `ontoggle`. A fold that heads its row (Session's "Why this session?", `title`) is set in body
  // type and ink; any other (the earlier changes, Profile's retired shoes) in the small type, in ink:
  // orange marks a screen's one action (DESIGN.md).
  let { open = false, controls, ontoggle, title = false, children } = $props();
</script>

<button type="button" class="fold" class:title aria-expanded={open} aria-controls={controls} onclick={ontoggle}>
  <span>{@render children()}</span>
  <svg class="chev" class:open viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
</button>

<style>
  .fold { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); width: 100%;
          min-height: 44px; padding: 0; background: none; border: none; cursor: pointer; text-align: left;
          font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-0); }
  .fold:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .chev { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2;
          stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .chev.open { transform: rotate(180deg); }
  .title { gap: var(--space-3); font-size: var(--fs-body); color: var(--ink-0); }
  .title .chev { width: 20px; height: 20px; stroke: var(--ink-2); }
</style>
