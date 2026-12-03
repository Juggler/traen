<script>
  // A segmented control (m003 TASK-009): a radio group, so a keyboard moves the choice with the
  // arrow keys and a screen reader hears it as one. The selected option is a raised white chip
  // with a control edge (3:1 on the track) and a bold label, never colour alone; each option is
  // at least 44 px either way on a coarse pointer. A Stats card's chips: five of them fit a phone.
  // An option can be `disabled`: it stays where it is, so the row never moves, says so to a screen
  // reader (aria-disabled) and a pointer (its title), and the arrow keys pass over it.
  let { options = [], value, onchange, label } = $props();

  function choose(o) {
    if (!o.disabled) onchange?.(o.id);
  }

  function key(event, index) {
    const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1
      : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    let next = index;
    for (let tries = 0; tries < options.length; tries += 1) {
      next = (next + step + options.length) % options.length;
      if (!options[next].disabled) break;
    }
    if (next === index || options[next].disabled) return;
    onchange?.(options[next].id);
    event.currentTarget.parentElement?.querySelectorAll("button")[next]?.focus();
  }
</script>

<div class="seg" role="radiogroup" aria-label={label}>
  {#each options as o, i (o.id)}
    <button type="button" role="radio" aria-checked={o.id === value} aria-disabled={o.disabled ? "true" : undefined}
            class:on={o.id === value} class:off={o.disabled} title={o.disabled ? o.reason : undefined}
            tabindex={o.id === value ? 0 : -1} onclick={() => choose(o)} onkeydown={(e) => key(e, i)}>
      <!-- The bold copy holds each option's width, so choosing one never moves its neighbours. -->
      <span class="t">{o.label}</span><span class="w" aria-hidden="true">{o.label}</span>
    </button>
  {/each}
</div>

<style>
  /* The track's hairline shows it on the page as on a card: on the page's grey alone it vanished (the design
     critic of 2026-12-03, the Activities filter). */
  .seg { display: inline-flex; max-width: 100%; border-radius: var(--r-control); background: var(--surface-2);
         box-shadow: inset 0 0 0 1px var(--border-1); }
  /* Wider than tall, so the chosen chip is a pill on a short label ("All", "6m"), never a radio's circle. */
  button { display: inline-grid; place-items: center; min-height: 36px; min-width: 44px; padding: 0 var(--space-3); border: none;
           border-radius: var(--r-control); background: none; font: 600 var(--fs-small) var(--font-ui); color: var(--ink-2);
           cursor: pointer; white-space: nowrap; touch-action: manipulation;
           transition: background-color var(--dur-1) var(--ease), color var(--dur-1) var(--ease); }
  @media (pointer: coarse) { button { min-height: 44px; min-width: 52px; } }
  .t, .w { grid-area: 1 / 1; }
  .w { font-weight: 700; visibility: hidden; }
  button.on { background: var(--surface); color: var(--ink-0); font-weight: 700;
              box-shadow: inset 0 0 0 1.5px var(--border-control), 0 1px 2px var(--border-2); }
  /* A choice the others rule out: inert in look, struck through so it never reads by colour alone. */
  button.off { cursor: default; color: var(--ink-3); text-decoration: line-through; text-decoration-thickness: 1px; }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
</style>
