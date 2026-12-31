<script>
  // The redesign's buttons (m003 UX-001, UX-004, UX-014). "primary" is the screen's one primary
  // action: the orange fill, a white bold label of 20 px (large text, 3.58:1) and a chevron.
  // "secondary" is outlined in the control edge; "quiet" is the one text action. Every one is
  // at least 44 px tall and wide, so a quiet "Add" is as easy to hit as a long label.
  //
  // A disabled button stays focusable (aria-disabled, not the native attribute), so a keyboard
  // and a screen reader still find it, and `reason` says why it cannot act: its description, and
  // on the screen under it once it takes focus or is pressed, until it can act again. `explain`
  // shows the reason whenever the button is disabled, for a control whose reason is not obvious
  // where it stands. It is drawn as a flat panel (ink-3 on the panel colour, no edge), never
  // dashed and never faded, so its label still reads (UI review 2026-12-02).
  // A busy one (aria-busy) is acting already ("Saving…"). Either ignores presses, a form's
  // submit included, and the primary one drops its chevron: it no longer points anywhere.
  // `chevron={false}` drops it too for a primary action that acts where it is ("Try again"):
  // the chevron means "this takes you somewhere".
  // A toggle (`aria-pressed`) once pressed is a state, not an action: drawn calm in the done tint,
  // at its own size, so nothing around it moves and no orange is left where the thumb was.
  let {
    variant = "primary",
    type = "button",
    disabled = false,
    busy = false,
    reason = null,
    explain = false,
    full = false,
    chevron = true,
    onclick,
    children,
    "aria-describedby": describedby = null,
    ...rest
  } = $props();

  const uid = $props.id();
  let focused = $state(false);
  let asked = $state(false); // pressed while disabled: the reason stays until the button can act
  $effect(() => {
    if (!disabled) asked = false;
  });
  const inert = $derived(disabled || busy);
  // The chevron: a primary action that takes you somewhere and can act now.
  const pointsOn = $derived(variant === "primary" && chevron && !inert);
  const shown = $derived(!!reason && disabled && (explain || focused || asked));
  const description = $derived([describedby, reason ? `${uid}-reason` : null].filter(Boolean).join(" ") || undefined);

  function press(event) {
    if (inert) {
      event.preventDefault();
      if (disabled) asked = true;
      return;
    }
    onclick?.(event);
  }
</script>

<button {...rest} {type} class="btn {variant}" class:full class:inert class:bare={!chevron} aria-disabled={disabled ? "true" : undefined}
        aria-busy={busy ? "true" : undefined} aria-describedby={description} onclick={press}
        onfocus={() => (focused = true)} onblur={() => (focused = false)}>
  <span class="lbl">{@render children?.()}</span>
  {#if pointsOn}
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  {/if}
</button>
<!-- The reason is the button's description, read when it takes focus, and shown under it then. -->
{#if reason}<span id="{uid}-reason" class="reason" hidden={!shown}>{reason}</span>{/if}

<style>
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: var(--space-3); min-width: 44px; min-height: 44px;
         border: none; cursor: pointer; transition: background-color var(--dur-1) var(--ease), border-color var(--dur-1) var(--ease); }
  .btn.inert { cursor: default; }
  .reason { display: block; margin-top: var(--space-1); font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .reason[hidden] { display: none; }
  .btn[aria-busy="true"] { cursor: progress; }
  .full { width: 100%; }
  .primary { height: 56px; justify-content: space-between; padding: 0 var(--space-5) 0 var(--space-6);
             border-radius: var(--r-control); background: var(--accent); color: var(--on-accent);
             font: 700 var(--fs-button) var(--font-ui); letter-spacing: 0.005em; }
  /* A primary drawn without a chevron (`chevron={false}`) centres its label: alone at the left of a
     full-width button it read as unfinished (the UI review's re-score, 12-02). One with a chevron keeps
     its place while busy or disabled, so the label does not jump. */
  .primary.bare { justify-content: center; padding: 0 var(--space-5); }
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
  /* Disabled: a flat panel with quiet ink, never a dashed edge. */
  .btn[aria-disabled="true"], .btn[aria-disabled="true"]:hover { background: var(--surface-2); color: var(--ink-3);
                                                                  border-color: transparent; }
  .quiet[aria-disabled="true"], .quiet[aria-disabled="true"]:hover { background: none; }
  /* A pressed toggle: the done tint and its ink, the same box. */
  .primary[aria-pressed="true"]:not([aria-disabled="true"]), .primary[aria-pressed="true"]:not([aria-disabled="true"]):hover:not(.inert),
  .secondary[aria-pressed="true"]:not([aria-disabled="true"]), .secondary[aria-pressed="true"]:not([aria-disabled="true"]):hover:not(.inert) {
    background: var(--done-surface); border-color: transparent; color: var(--done-ink); }
  .primary[aria-pressed="true"] { font: 600 var(--fs-body) var(--font-ui); }
  /* What it marks was done in part: the partial tint its badge wears, never the done one. */
  .btn[data-state="partial"][aria-pressed="true"], .btn[data-state="partial"][aria-pressed="true"]:hover:not(.inert):not([aria-disabled="true"]) {
    background: var(--warn-soft); color: var(--warn); }
</style>
