<script>
  // Who changed an entry of the athlete's last, when, and what it was, with the way to take that back (`OwnTouch`,
  // traen/pages/dashboard/own_touch.py): over the form its row opens to.
  import Button from "../Button.svelte";
  import EditError from "./EditError.svelte";
  import { spanLabel } from "../../dates.js";
  import { withoutIds } from "../../words.js";
  /** `of`: what the entry is called, for the Undo a screen reader hears. */
  let { touched, of, today, edit, onundo } = $props();
  const did = $derived(touched.added ? "Added" : touched.was.length ? "Changed" : "Brought back");
</script>

<div class="touched">
  <div class="say">
    <p>{did} {spanLabel(touched.on, touched.on, today)}, {touched.by}</p>
    {#each touched.was as was (was.label)}
      <p class="was">{was.label} was {was.text ? withoutIds(was.text) : "not set"}</p>
    {/each}
  </div>
  {#if touched.undo}
    <Button variant="quiet" chevron={false} busy={edit.view.busy === "undo"} aria-label="Undo the last change of {of}"
            onclick={onundo}>Undo</Button>
  {/if}
</div>
<EditError {edit} at="undo" />

<style>
  .touched { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); }
  .say { min-width: 0; padding-top: 11px; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-1); }
  .say p { margin: 0; overflow-wrap: anywhere; }
  /* A long text says its first lines (a screen reader hears it whole). */
  .was { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .say .was { color: var(--ink-2); }
</style>
