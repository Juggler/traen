<script>
  // The redesign's buttons (m003 UX-001, UX-004, UX-014). "primary" is the screen's one primary
  // action: the orange fill, a white bold label of 20 px (large text, 3.58:1) and a chevron.
  // "secondary" is outlined in the control edge; "quiet" is the one text action. Every one is
  // at least 44 px tall.
  //
  // A disabled button stays focusable (aria-disabled, not the native attribute), so a keyboard
  // and a screen reader still find it, and `reason` says why it cannot act: its description, and
  // on the screen under it once it takes focus or is pressed. It is drawn quiet (ink-3 on the
  // panel, a dashed edge), never faded, so its label still reads.
  // A busy one (aria-busy) is acting already ("Saving…"). Either ignores presses, a form's
  // submit included, and the primary one drops its chevron: it no longer points anywhere.
  // `chevron={false}` drops it too for a primary action that acts where it is ("Try again"):
  // the chevron means "this takes you somewhere".
  let {
    variant = "primary",
    type = "button",
    disabled = false,
    busy = false,
    reason = null,
    full = false,
    chevron = true,
    onclick,
    children,
    "aria-describedby": describedby = null,
    ...rest
  } = $props();

  const uid = $props.id();
  let shown = $state(false); // the reason, on the screen once the disabled button is focused or pressed
  const inert = $derived(disabled || busy);
  const description = $derived([describedby, reason ? `${uid}-reason` : null].filter(Boolean).join(" ") || undefined);

  function press(event) {
    if (inert) {
      event.preventDefault();
      if (reason && disabled) shown = true;
      return;
    }
    onclick?.(event);
  }
</script>

<button {...rest} {type} class="btn {variant}" class:full class:inert aria-disabled={disabled ? "true" : undefined}
        aria-busy={busy ? "true" : undefined} aria-describedby={description} onclick={press}
        onfocus={() => (shown = !!reason && disabled)} onblur={() => (shown = false)}>
  <span class="lbl">{@render children?.()}</span>
  {#if variant === "primary" && chevron && !inert}
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  {/if}
</button>
<!-- The reason is the button's description, read when it takes focus, and shown under it then. -->
{#if reason}<span id="{uid}-reason" class="reason" hidden={!shown}>{reason}</span>{/if}

<style>
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: var(--space-3); min-height: 44px;
         border: none; cursor: pointer; transition: background-color var(--dur-1) var(--ease), border-color var(--dur-1) var(--ease); }
  .btn.inert { cursor: default; }
  .btn[aria-disabled="true"] { background: var(--surface-2); color: var(--ink-3); border: 1.5px dashed var(--border-control); }
  .quiet[aria-disabled="true"] { background: none; border: none; }
  .reason { display: block; margin-top: var(--space-1); font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .reason[hidden] { display: none; }
  .btn[aria-busy="true"] { cursor: progress; }
  .full { width: 100%; }
  .primary { height: 56px; justify-content: space-between; padding: 0 var(--space-5) 0 var(--space-6);
             border-radius: var(--r-control); background: var(--accent); color: var(--on-accent);
             font: 700 var(--fs-button) var(--font-ui); letter-spacing: 0.005em; }
  .primary:hover:not(.inert) { background: var(--accent-press); }
  .primary svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 2.2;
                 stroke-linecap: round; stroke-linejoin: round; }
  .primary:focus-visible { outline: 3px solid var(--ink-0); outline-offset: 3px; }
  .secondary { height: 48px; padding: 0 var(--space-5); border-radius: var(--r-control); background: var(--surface);
               border: 1.5px solid var(--border-control); color: var(--ink-0); font: 600 var(--fs-body) var(--font-ui); }
  .secondary:hover:not(.inert) { background: var(--surface-2); }
  .quiet { padding: 0 var(--space-1); background: none; color: var(--ink-0); font: 600 var(--fs-ui) var(--font-ui);
           text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .secondary:focus-visible, .quiet:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
</style>
