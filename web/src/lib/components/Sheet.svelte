<script>
  // A bottom sheet over the screen (m003 TASK-009). It covers at most half the viewport, the
  // safe-area inset included, so the screen it was opened from stays visible above it. It is a
  // modal dialog labelled by its title: Escape, the close button and a tap on the backdrop
  // dismiss it. Opening it puts focus on the close button, where it shows (and a phone keyboard
  // stays down). While it is open, Tab stays inside and keys stay out of the screen behind (the
  // Stats reel binds the arrow keys, "i" and "/" on the window); when it closes, focus goes back
  // to whatever opened it. It slides in over --dur-2, and does not move under reduced motion.
  //
  //   <Sheet bind:open title="Why this session" onclose={…}>
  //     …the body, which scrolls…
  //     {#snippet actions()}…a link beside the title…{/snippet}
  //     {#snippet footer()}…pinned under the body, such as a composer…{/snippet}
  //   </Sheet>
  //
  // `size="full"` lets a list to work through (the Stats index) take the screen's height, less a
  // strip at the top; everything else keeps the half-height sheet.
  //
  // `onclose` runs when the athlete dismisses it; `bind:scroller` hands out the body's scrolling
  // element. Render it outside any transformed ancestor: a transform would become the containing
  // block of its `position: fixed`.
  import { trapFocus } from "../focusTrap.js";

  let {
    open = $bindable(false),
    title,
    onclose,
    actions,
    footer,
    children,
    scroller = $bindable(null),
    size = "half",
  } = $props();

  const uid = $props.id();
  const titleId = `${uid}-title`;
  const closeId = `${uid}-close`;

  // The attachment runs once the sheet's children are in the document, the close button included.
  const trap = (node) => trapFocus(node, { initial: node.ownerDocument.getElementById(closeId) });

  function close() {
    open = false;
    onclose?.();
  }

  // Svelte delegates keydown to the app root, so this runs after the handlers inside the sheet
  // (a composer's Enter) and stops the event before the window's listeners see it.
  function onkeydown(event) {
    event.stopPropagation();
    if (event.key === "Escape" && !event.isComposing && !event.defaultPrevented) {
      event.preventDefault();
      close();
    }
  }

  // iOS draws the software keyboard over the page without resizing it (Android resizes the page,
  // as index.html asks), which would leave a sheet's text field under the keyboard. Lift the
  // sheet by the keyboard's height and keep it inside what is still visible.
  function clearKeyboard(node) {
    const vv = window.visualViewport;
    if (!vv) return;
    const fit = () => {
      const page = document.documentElement.clientHeight;
      const zoomed = vv.scale > 1.01; // pinch-zoomed: the two heights no longer compare
      const lift = zoomed ? 0 : Math.max(0, page - vv.height - vv.offsetTop);
      node.style.setProperty("--sheet-lift", `${Math.round(lift)}px`);
      node.style.setProperty("--sheet-room", `${Math.round(zoomed ? page : vv.height)}px`);
    };
    vv.addEventListener("resize", fit);
    vv.addEventListener("scroll", fit);
    fit();
    return () => {
      vv.removeEventListener("resize", fit);
      vv.removeEventListener("scroll", fit);
    };
  }
</script>

{#if open}
  <!-- Touches stop here too: the pull-to-refresh gesture listens on the window. -->
  <div class="layer" role="presentation" ontouchstart={(event) => event.stopPropagation()}>
    <div class="scrim" role="presentation" onclick={close}></div>
    <div
      class="sheet"
      class:full={size === "full"}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      tabindex="-1"
      {onkeydown}
      {@attach trap}
      {@attach clearKeyboard}
    >
      <header class="head">
        <h2 class="title" id={titleId}>{title}</h2>
        {@render actions?.()}
        <button class="close" id={closeId} type="button" aria-label="Close" onclick={close}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12 M18 6L6 18" /></svg>
        </button>
      </header>
      <div class="body" bind:this={scroller}>{@render children?.()}</div>
      {#if footer}<div class="foot">{@render footer()}</div>{/if}
    </div>
  </div>
{/if}

<style>
  /* Above the bottom navigation (z-index 50), which the sheet covers. */
  .layer { position: fixed; inset: 0; z-index: 60; }
  .scrim {
    position: absolute; inset: 0; background: var(--scrim);
    touch-action: none; -webkit-tap-highlight-color: transparent;
    animation: fade var(--dur-2) var(--ease);
  }
  /* At most half the viewport with the safe-area inset (box-sizing is border-box), never taller
     than what the keyboard leaves visible, and a centred column on wide screens. */
  .sheet {
    position: absolute; left: 0; right: 0; bottom: var(--sheet-lift, 0px);
    width: min(100%, 40rem); margin-inline: auto;
    display: flex; flex-direction: column;
    max-height: 50vh;
    max-height: min(50dvh, var(--sheet-room, 50dvh));
    padding:
      0
      env(safe-area-inset-right)
      max(0px, calc(env(safe-area-inset-bottom) - var(--sheet-lift, 0px)))
      env(safe-area-inset-left);
    background: var(--surface); color: var(--ink-1);
    border-radius: var(--r-card) var(--r-card) 0 0;
    box-shadow: var(--shadow-sheet);
    outline: none;
    animation: rise var(--dur-2) var(--ease);
  }
  /* "full": a list to work through, such as the Stats index, not a note to read over the screen
     (UX-011's half-height rule is for what a sheet is about, a chart or a session, staying in view). */
  .sheet.full { max-height: calc(100vh - var(--space-7));
                max-height: min(calc(100dvh - var(--space-7)), var(--sheet-room, 100dvh)); }
  .head {
    flex: none; display: flex; align-items: center; gap: var(--space-1);
    padding: var(--space-1) var(--space-1) var(--space-1) var(--space-4);
    border-bottom: 1px solid var(--divider);
  }
  .title {
    flex: 1; min-width: 0; margin: 0;
    font: 700 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0);
    overflow-wrap: anywhere;
  }
  .close {
    flex: none; width: 44px; height: 44px; padding: 0;
    display: inline-flex; align-items: center; justify-content: center;
    border: none; border-radius: var(--r-control); background: none; color: var(--ink-2); cursor: pointer;
    touch-action: manipulation; -webkit-tap-highlight-color: transparent;
  }
  .close:hover, .close:active { color: var(--ink-0); background: var(--surface-2); }
  .close:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .close svg { width: 20px; height: 20px; display: block; }
  .body {
    flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain;
    -webkit-overflow-scrolling: touch; padding: 0 var(--space-4);
  }
  .foot { flex: none; border-top: 1px solid var(--divider); padding: var(--space-2) var(--space-3) var(--space-3); }
  @keyframes rise { from { transform: translateY(100%); } }
  @keyframes fade { from { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) {
    .sheet, .scrim { animation: none; }
  }
</style>
