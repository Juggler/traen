<script>
  // The Stats index (m003 TASK-013 keeps it whole): every chart by chapter, a tap away, and "Choose
  // and order", where the athlete picks the charts Stats shows and drags (or arrows) them into
  // their own order. It opens in the shared sheet at full height, so it closes as every sheet does
  // (Escape, the close button, the backdrop) and gives focus back to the Index button.
  import Sheet from "./Sheet.svelte";
  import { CATEGORIES, VIEWS } from "../views.js";
  import { moveStatBy, reorderStat, setStatVisible } from "../statsPrefs.js";

  let { open = $bindable(false), built, preferences, current = null, onselect, onchange, onreset } = $props();
  const byId = new Map(VIEWS.map((v) => [v.id, v]));
  const hidden = $derived(new Set(preferences.hidden));
  const ordered = $derived(preferences.order.map((id) => byId.get(id)).filter((v) => v && built.has(v.id)));
  const orderedVisible = $derived(ordered.filter((v) => !hidden.has(v.id)));
  const visibleCount = $derived(orderedVisible.length);
  const byCat = (cat) => VIEWS.filter((v) => v.cat === cat && built.has(v.id) && !hidden.has(v.id));

  let editing = $state(false);
  let dragging = $state(null);
  let listEl = $state();
  // Each opening starts on the index, not in the middle of an edit left open last time.
  $effect(() => { if (!open) editing = false; });

  function updateOrder(order) {
    if (order === preferences.order) return;
    onchange({ ...preferences, customized: true, order });
  }

  function toggle(id, visible) {
    const next = setStatVisible(preferences, id, visible);
    if (next !== preferences) onchange(next);
  }

  function beginDrag(event, id) {
    if (event.button !== 0) return;
    dragging = id;
    event.currentTarget.setPointerCapture(event.pointerId);
    event.preventDefault();
  }

  function drag(event) {
    if (!dragging) return;
    const row = document.elementFromPoint(event.clientX, event.clientY)?.closest("[data-stat-id]");
    const target = row?.dataset.statId;
    if (target && target !== dragging) updateOrder(reorderStat(preferences.order, dragging, target));

    const bounds = listEl?.getBoundingClientRect();
    if (!bounds) return;
    if (event.clientY < bounds.top + 56) listEl.scrollBy({ top: -16 });
    else if (event.clientY > bounds.bottom - 56) listEl.scrollBy({ top: 16 });
  }

  function endDrag(event) {
    if (!dragging) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    dragging = null;
  }

  function moveKey(event, id) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    updateOrder(moveStatBy(preferences.order, id, event.key === "ArrowUp" ? -1 : 1));
  }
</script>

<Sheet bind:open title={editing ? "Choose your charts" : "Stats index"} size="full">
  {#if editing}
    <p class="intro">Choose the charts Stats shows. Drag a row by its handle, or use the arrow keys on it, to set the order.</p>
    <div class="edit-list" bind:this={listEl}>
      {#each ordered as view (view.id)}
        <div class="edit-row" class:dragging={dragging === view.id} data-stat-id={view.id}>
          <button
            class="grip"
            aria-label={`Move ${view.title}. Use the arrow keys or drag.`}
            title="Drag to reorder"
            onpointerdown={(event) => beginDrag(event, view.id)}
            onpointermove={drag}
            onpointerup={endDrag}
            onpointercancel={endDrag}
            onkeydown={(event) => moveKey(event, view.id)}
            onclick={(event) => event.preventDefault()}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 8h14 M5 12h14 M5 16h14" /></svg>
          </button>
          <label>
            <input
              type="checkbox"
              checked={!hidden.has(view.id)}
              disabled={!hidden.has(view.id) && visibleCount === 1}
              onchange={(event) => toggle(view.id, event.currentTarget.checked)}
            />
            <span class="check" aria-hidden="true">
              <svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
            </span>
            <span class="copy">
              <span class="name">{view.title}</span>
              <span class="where">{view.cat}</span>
            </span>
          </label>
        </div>
      {/each}
    </div>
  {:else}
    <div class="browse">
      {#if preferences.customized}
        <h3 class="cat">Your order</h3>
        <div class="rows">
          {#each orderedVisible as view (view.id)}
            <button class="row" aria-current={view.id === current ? "true" : undefined} onclick={() => onselect(view.id)}>{view.title}</button>
          {/each}
        </div>
      {:else}
        {#each CATEGORIES as cat}
          {#if byCat(cat).length}
            <h3 class="cat">{cat}</h3>
            <div class="rows">
              {#each byCat(cat) as view (view.id)}
                <button class="row" aria-current={view.id === current ? "true" : undefined} onclick={() => onselect(view.id)}>{view.title}</button>
              {/each}
            </div>
          {/if}
        {/each}
      {/if}
    </div>
  {/if}

  {#snippet footer()}
    {#if editing}
      <div class="actions">
        <button class="reset" onclick={onreset}>Reset to the standard order</button>
        <button class="done" onclick={() => (editing = false)}>Done</button>
      </div>
    {:else}
      <button class="customize" onclick={() => (editing = true)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 7h14 M5 12h14 M5 17h14 M9 5v4 M15 10v4 M11 15v4" /></svg>
        Choose and order
      </button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .intro { margin: var(--space-3) 0; color: var(--ink-1); font: 400 var(--fs-ui)/1.45 var(--font-ui); max-width: 52ch; }
  .browse { padding-bottom: var(--space-3); }
  .cat { margin: var(--space-4) 0 var(--space-1); font: 700 var(--fs-small) var(--font-ui); color: var(--ink-2); }
  .rows { display: grid; grid-template-columns: 1fr 1fr; gap: 0 var(--space-4); }
  .row {
    text-align: left; background: none; border: none; border-bottom: 1px solid var(--divider); border-radius: 0;
    padding: var(--space-2) var(--space-1); font: 500 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0); cursor: pointer;
    min-height: 44px; display: flex; align-items: center;
  }
  .row:hover { background: var(--surface-2); }
  /* The chart in view: the selected state, a bar in the accent and the name in bold. */
  .row[aria-current="true"] { font-weight: 700; box-shadow: inset 3px 0 0 var(--accent); padding-left: var(--space-3); }
  .row:focus-visible, button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  .edit-list { border-top: 1px solid var(--divider); }
  .edit-row { min-height: 56px; display: flex; align-items: center; border-bottom: 1px solid var(--divider); background: var(--surface); }
  .edit-row.dragging { background: var(--surface-2); }
  .grip {
    flex: 0 0 44px; width: 44px; height: 44px; display: grid; place-items: center;
    border: none; background: none; color: var(--ink-2); cursor: grab; touch-action: none; border-radius: var(--r-control);
  }
  .grip:active { cursor: grabbing; }
  .grip svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; }
  label { flex: 1; min-width: 0; min-height: 56px; display: flex; align-items: center; gap: var(--space-3); cursor: pointer; }
  input { position: absolute; opacity: 0; pointer-events: none; }
  /* A chosen chart: the selected state's accent, with a tick; an unchosen one: an empty box with a control edge. */
  .check { width: 22px; height: 22px; flex: 0 0 22px; display: grid; place-items: center; border-radius: var(--r-tag);
           border: 1.5px solid var(--border-control); background: var(--surface); }
  .check svg { width: 16px; height: 16px; fill: none; stroke: transparent; stroke-width: 2.4; stroke-linecap: round;
               stroke-linejoin: round; }
  input:checked + .check { background: var(--accent-text); border-color: var(--accent-text); }
  input:checked + .check svg { stroke: var(--on-accent); }
  input:focus-visible + .check { outline: 2px solid var(--accent); outline-offset: 2px; }
  input:disabled + .check { border-style: dashed; }
  .copy { min-width: 0; display: flex; flex-direction: column; gap: 2px; padding: var(--space-2) var(--space-3) var(--space-2) 0; }
  .name { color: var(--ink-0); font: 600 var(--fs-ui)/1.3 var(--font-ui); }
  .where { color: var(--ink-2); font: 500 var(--fs-meta) var(--font-ui); }

  .actions { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  .actions button, .customize { min-height: 44px; padding: 0 var(--space-4); border-radius: var(--r-control); cursor: pointer;
                                font: 600 var(--fs-ui) var(--font-ui); touch-action: manipulation; }
  .reset { border: none; background: none; color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px;
           padding: 0 var(--space-1); }
  .done, .customize { border: 1.5px solid var(--border-control); background: var(--surface); color: var(--ink-0); }
  .done:hover, .customize:hover { background: var(--surface-2); }
  .customize { display: inline-flex; align-items: center; gap: var(--space-2); }
  .customize svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; }
  @media (max-width: 720px) { .rows { grid-template-columns: 1fr; } }
</style>
