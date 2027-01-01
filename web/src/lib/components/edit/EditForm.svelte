<script>
  // The panel of an open form (editInPlace.svelte.js): its fields one under another, then what saves it, Cancel, and at
  // the far end what takes the entry away. How a field looks is this file's: a `Field`, or what a card writes itself as
  // `.field` (its `.flabel` over the control, its `.help` under it), and `.pair`, two fields beside each other where they
  // fit. Every control is 44 px tall, with the control's edge and the body size, so a phone does not zoom.
  import Button from "../Button.svelte";
  import EditError from "./EditError.svelte";
  /** `takeaway`: `{ label, act }`, where the entry can be taken away; `foot`: what happens once it is saved. */
  let { edit, label, save, onsave, takeaway = null, foot, children } = $props();
</script>

<form class="form" onsubmit={onsave} novalidate aria-label={label}>
  {@render children()}
  <EditError {edit} at="save" />
  <EditError {edit} at="remove" />
  <div class="acts">
    <Button type="submit" variant="primary" chevron={false} busy={edit.view.busy === "save"}>{save}</Button>
    <Button variant="quiet" chevron={false} onclick={edit.close}>Cancel</Button>
    {#if takeaway}
      <span class="away">
        <Button variant="quiet" chevron={false} busy={edit.view.busy === "remove"} onclick={takeaway.act}>{takeaway.label}</Button>
      </span>
    {/if}
  </div>
  <p class="help">{foot}</p>
</form>

<style>
  .form { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-3); border-radius: var(--r-card);
          background: var(--surface-2); border: 1px solid var(--border-1); min-width: 0; }
  .form :global(.field) { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .form :global(.pair) { display: flex; flex-wrap: wrap; gap: var(--space-3); }
  .form :global(.pair .field) { flex: 1 1 160px; }
  .form :global(.flabel) { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .form :global(.flabel small) { margin-left: var(--space-1); font: 500 var(--fs-caption) var(--font-ui); }
  .form :global(.help) { margin: 0; font: 400 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-2); }
  .form :global(input:not([type="checkbox"])), .form :global(select), .form :global(textarea) {
    min-height: 44px; min-width: 0; width: 100%; box-sizing: border-box; padding: 0 var(--space-3); border-radius: var(--r-control);
    border: 1.5px solid var(--border-control); background: var(--surface); color: var(--ink-0); font: 500 var(--fs-body) var(--font-ui); }
  .form :global(textarea) { field-sizing: content; min-height: 72px; padding: var(--space-2) var(--space-3); border-radius: var(--r-inner);
                            resize: vertical; line-height: 1.45; }
  .form :global(:is(input, select, textarea):focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }
  .form :global([aria-invalid="true"]) { border-color: var(--missed); }
  /* Safari centres a date's value in its box; it reads from the left as the fields around it do. */
  .form :global(input[type="date"]::-webkit-date-and-time-value) { text-align: left; }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .away { margin-left: auto; }
</style>
