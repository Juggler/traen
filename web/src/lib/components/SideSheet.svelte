<script>
  // A sheet from the right over the whole window (the desktop calendar's D6), the side navigation
  // included: the Calendar's grid opens a session in it, so the weeks stay where they were behind its
  // scrim. It is a modal dialog, named by what it shows (`label`): opening it puts focus on its close
  // button and keeps Tab inside (focusTrap.js); Escape, the close button and a click on the scrim close
  // it, and focus goes back to whatever opened it. Its body is on the page's background, so the card it
  // holds (the session's own) is never a card in a card. It slides in from the right on the sheet's
  // curve (DESIGN.md, principle 8; transform and opacity only), and does not move under reduced motion.
  // The bottom sheet (Sheet.svelte) is the phone's: it rises from below and holds a note, not a screen.
  //
  //   <SideSheet bind:open label="Easy run" onclose={…}>…the body, which scrolls…</SideSheet>
  //
  // `onclose` runs when the athlete dismisses it. Render it outside any transformed ancestor: a
  // transform would become the containing block of its `position: fixed`.
  import { trapFocus } from "../focusTrap.js";

  let { open = $bindable(false), label, onclose, children } = $props();

  const uid = $props.id();
  const closeId = `${uid}-close`;

  // The attachment runs once the sheet's children are in the document, the close button included.
  const trap = (node) => trapFocus(node, { initial: node.ownerDocument.getElementById(closeId) });

  function close() {
    open = false;
    onclose?.();
  }

  // Svelte delegates keydown to the app root, so this runs after the handlers inside the sheet (a
  // composer's Enter) and stops the event before the window's listeners see it.
  function onkeydown(event) {
    event.stopPropagation();
    if (event.key === "Escape" && !event.isComposing && !event.defaultPrevented) {
      event.preventDefault();
      close();
    }
  }
</script>

{#if open}
  <div class="layer" role="presentation">
    <div class="scrim" role="presentation" data-scrim onclick={close}></div>
    <div class="side" role="dialog" aria-modal="true" aria-label={label} tabindex="-1" {onkeydown} {@attach trap}>
      <header class="head">
        <button class="close" id={closeId} type="button" aria-label="Close" onclick={close}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12 M18 6L6 18" /></svg>
        </button>
      </header>
      <div class="body">{@render children?.()}</div>
    </div>
  </div>
{/if}

<style>
  /* Above the navigation (the side navigation and the bottom one, z-index 50) and the top bar. */
  .layer { position: fixed; inset: 0; z-index: 60; }
  .scrim { position: absolute; inset: 0; background: var(--scrim); animation: fade var(--dur-sheet) var(--ease-sheet); }
  /* 460 px, the window's height, at the right edge; never wider than the window leaves. */
  .side { position: absolute; top: 0; right: 0; bottom: 0; width: min(460px, 100%); display: flex;
          flex-direction: column; background: var(--app-bg); border-left: 1px solid var(--border-1); outline: none;
          animation: slide var(--dur-sheet) var(--ease-sheet); }
  .head { flex: none; display: flex; justify-content: flex-end; padding: var(--space-2) var(--space-2) 0; }
  .close { width: 44px; height: 44px; padding: 0; display: inline-flex; align-items: center; justify-content: center;
           border: none; border-radius: var(--r-control); background: none; color: var(--ink-1); cursor: pointer; }
  .close:hover { color: var(--ink-0); background: var(--surface-2); }
  .close:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .close svg { width: 22px; height: 22px; display: block; }
  /* The session, as on its own page: its column on the page's background, scrolling inside the sheet. */
  .body { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain;
          padding: 0 var(--space-4) var(--space-6); }
  @keyframes slide { from { transform: translateX(100%); opacity: 0.6; } }
  @keyframes fade { from { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) {
    .side, .scrim { animation: none; }
  }
</style>
