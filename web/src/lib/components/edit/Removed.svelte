<script>
  // What was taken out of a card not long ago, folded under it: what each entry was, who took it out and when, and its
  // way back (ownEntries.svelte.js).
  import Button from "../Button.svelte";
  import Fold from "../Fold.svelte";
  import EditError from "./EditError.svelte";
  import { spanLabel } from "../../dates.js";
  /** `own`: the card's entries; `nameOf` and `saidOf`: what an entry is called, and what it said, in a line. */
  let { own, today, nameOf, saidOf } = $props();
  const { edit } = $derived(own);
</script>

{#if own.removed.length}
  <div class="removed">
    <Fold open={own.removedOpen} controls={edit.idOf("removed")} ontoggle={own.toggleRemoved}>Removed ({own.removed.length})</Fold>
    <ul id={edit.idOf("removed")} hidden={!own.removedOpen} aria-label="Removed">
      {#each own.removed as e (e.id)}
        {@const said = saidOf(e)}
        <li>
          <div class="gone">
            <div class="what">
              <span class="name">{nameOf(e)}</span>
              {#if said}<span class="sub clamp tnum">{said}</span>{/if}
              <span class="sub tnum">Removed {spanLabel(e.removed_on, e.removed_on, today)}, {e.by}</span>
            </div>
            <Button id={edit.idOf(`back-${e.id}`)} variant="quiet" chevron={false} busy={edit.view.busy === e.id} aria-label="Bring back {nameOf(e)}"
                    onclick={() => own.bringBack(e)}>Bring back</Button>
          </div>
          <EditError {edit} at={e.id} />
        </li>
      {/each}
    </ul>
  </div>
{/if}

<style>
  .removed { margin-top: var(--space-3); }
  ul { list-style: none; margin: 0; padding: 0; }
  ul[hidden] { display: none; }
  li { min-width: 0; border-top: 1px solid var(--divider); }
  .gone { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-2) 0; }
  .gone > :global(.btn) { flex: 0 0 auto; white-space: nowrap; }
  .what { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .name { font: 600 var(--fs-ui)/1.35 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .sub { font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
</style>
