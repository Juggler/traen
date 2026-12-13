<script>
  // One Stats card: its title, one big number with its unit and caption, the chips, the plot, one
  // sentence, and a note only where the view or the chosen option has one (DESIGN.md, "The card"). A
  // card has up to two rows of chips (a sport, a measure) and a row of ranges (3m to 2y). The chips
  // choose the option, and the number, the plot and the sentence follow it, all three on the option;
  // the range chooses what the option says (built per range on the server) and how far back the plot
  // is drawn. A chip the
  // others rule out is drawn disabled where it always is, so no row moves. The choice outlives the
  // card, so a phone turned sideways and a trip to an activity keep it. A chip with no number draws no
  // figure, holding its place so the chips stay still; with no plot, the sentence takes the plot's
  // place. No card has a photo (WP24).
  //
  // `focal` is the card in view. On the swiped reel the others are inert (out of the tab order and the
  // accessibility tree), so Tab cannot wander into a neighbour and scroll the reel. `immersive` strips
  // the card to its plot: a phone held sideways, where `detail` shows the sentence over it. `grid` is a
  // card in the wide screen's grid: one wide enough sets its chips beside its title and figure (DESIGN.md,
  // "Desktop"), so it is shorter by their lines; the reel's cards keep them under, whatever the phone. `open`
  // makes it a glance (a wide Today's): no chips, the choice Stats last kept, and "Open in Stats", which `open`
  // answers, where the chips would stand.
  import { untrack } from "svelte";
  import ChartRenderer from "./ChartRenderer.svelte";
  import FigureBlock from "./FigureBlock.svelte";
  import SegmentedControl from "./SegmentedControl.svelte";
  import {
    chipLines, chipRows, chosenOption, chosenRange, optionText, rememberChoice, rememberedChoice,
  } from "../stats/card.js";

  let { meta, view, mounted = false, immersive = false, focal = true, detail = false, grid = false, open = null } = $props();
  const uid = $props.id();

  let choice = $state(untrack(() => rememberedChoice(meta.id)));
  const option = $derived(chosenOption(view, choice.picks));
  const rows = $derived(chipRows(view, option));
  const ranges = $derived(view.ranges ?? []);
  const lines = $derived(chipLines(rows, ranges.length > 0));
  const range = $derived(chosenRange(view, choice.range));
  const text = $derived(optionText(option, range));
  const holdsFigure = $derived(view.options.some((o) => o.value != null
    || Object.values(o.by_range ?? {}).some((t) => t.value != null)));

  function choose(next) {
    choice = next;
    rememberChoice(meta.id, next);
  }
  // A chip keeps the chips shown on the other rows: the picks start from the option on screen.
  const pick = (row, key) => choose({ ...choice, picks: { ...option.chips, [row]: key } });
</script>

<article class="reelcard" class:immersive class:grid data-reel-card data-view={meta.id}
         data-focal={focal ? "true" : undefined} data-option={option.key} aria-labelledby="{uid}-title" inert={!focal}
         aria-describedby="{uid}-takeaway">
  <div class="inner card" data-reel-inner>
    <div class="top">
      <header class="head">
        <h3 class="title" id="{uid}-title">{meta.title}</h3>
        {#if holdsFigure}
          <div class="fig">
            {#if text.value != null}<FigureBlock value={text.value} unit={text.unit} caption={text.caption} />{/if}
          </div>
        {/if}
      </header>
      {#if open}
        <button type="button" class="open" onclick={open}>Open in Stats</button>
      {:else if lines.length && !immersive}
        <!-- The rows wrap where the card is narrow, the ranges at the right end of their line; on a wide
             card they stand beside the title in the lines `chipLines` makes, else under it. -->
        <div class="chips">
          {#each lines as line, i (i)}
            <div class="line">
              {#each line as row (row.key)}
                <div class="row" data-row={row.key}>
                  <SegmentedControl label="{meta.title}: {row.label}" value={row.value}
                                    onchange={(key) => pick(row.key, key)} options={row.chips} />
                </div>
              {/each}
              {#if ranges.length && i === lines.length - 1}
                <div class="row ranges" data-row="range">
                  <SegmentedControl label="{meta.title}: range" value={range?.key}
                                    onchange={(key) => choose({ ...choice, range: key })}
                                    options={ranges.map((r) => ({ id: r.key, label: r.key }))} />
                </div>
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    </div>
    <div class="chart">
      {#if !option.plot}
        <div class="nodata"><p id="{uid}-takeaway">{text.takeaway}</p></div>
      {:else if mounted}
        <!-- Keyed by chip and range: a readout pinned on one plot does not stay on the next. -->
        {#key `${option.key}@${range?.key ?? ""}`}<ChartRenderer plot={option.plot} {range} />{/key}
      {:else}
        <div class="skeleton" aria-hidden="true"></div>
      {/if}
    </div>
    {#if option.plot || view.note || option.note}
      <div class="explain">
        {#if option.plot}<p class="takeaway" id="{uid}-takeaway">{text.takeaway}</p>{/if}
        {#if view.note}<p class="note">{view.note}</p>{/if}
        {#if option.note}<p class="note">{option.note}</p>{/if}
      </div>
    {/if}
    {#if immersive && detail}
      <div class="im-detail"><p>{text.takeaway}</p></div>
    {/if}
  </div>
</article>

<style>
  .reelcard {
    /* Hold the card at its reel width: left at min-width auto, wide content widened the card past
       the screen edge. */
    flex: 0 0 var(--reel-card-w, auto);
    min-width: 0;
    scroll-snap-align: center;
    scroll-margin-top: var(--space-4);
    transform-origin: center center;
  }
  /* The swiped reel's conveyor writes a transform per frame: on their own layers, so no plot repaints. */
  @media (max-width: 720px) {
    .reelcard { will-change: transform, opacity; }
    .inner { will-change: transform; }
  }
  /* On the swiped reel the card is exactly as tall as the screen has room for (--card-h, Stats.svelte);
     in the grid it fills its row. The plot takes what the rest leaves, so no chip and no sentence can
     push a card past its height. */
  .inner {
    position: relative; overflow: hidden; box-sizing: border-box;
    height: var(--card-h, 100%); min-height: 0;
    padding: var(--space-4);
    display: flex; flex-direction: column; gap: var(--space-3);
  }

  /* The title and figure, then the chips under them: the phone's order, and a narrow card's. */
  .top { flex: none; display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .head { flex: none; display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  .title { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); white-space: nowrap; overflow: hidden;
           text-overflow: ellipsis; }
  /* A figure's place, held when a chip has no number, so the chips under it stay still. */
  .fig { min-height: 60px; min-width: 0; }
  /* A figure keeps its unit beside it; a long caption wraps under it instead. */
  .fig :global(.num) { flex-wrap: nowrap; }
  .chips { flex: none; min-width: 0; display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  /* A line is only the wide card's: under the title its rows wrap as one flow. */
  .line { display: contents; }
  .row { min-width: 0; max-width: 100%; }
  .ranges { margin-left: auto; }
  /* A glance's way to Stats: the Season card's "Open plan", at the top right whatever the card's width. */
  .top:has(> .open) { flex-direction: row; align-items: flex-start; justify-content: space-between; gap: var(--space-3); }
  .open { flex: none; min-height: 44px; margin-top: calc(-1 * var(--space-2)); padding: 0 var(--space-1);
          background: none; border: none; cursor: pointer; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0);
          text-decoration: underline; text-underline-offset: 3px; }
  .open:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* A card of the wide screen's grid is its own container, so the chips follow the card's width, never the
     window's: a card in a narrow column keeps them under, as the phone does. */
  .reelcard.grid { container: statcard / inline-size; }
  /* Wide enough, the chips stand beside the title and figure, right-aligned, in at most two lines, and the
     card is shorter by their lines (DESIGN.md, "Desktop"). The title and figure keep at least 128 px, the
     widest figure most cards draw, and never less than the title's own width; a card whose chips do not fit
     beside them takes them onto a line under, at the right. The figure's width counts, so a chip that
     changes it could move the chips only on the few pixels where a card just fits. */
  @container statcard (min-width: 400px) {
    .top { flex-direction: row; flex-wrap: wrap; align-items: flex-start; column-gap: var(--space-4); }
    .head { flex: 1 1 128px; min-width: min-content; }
    /* Beside the chips the caption may take two lines: two of a length, never one word alone. */
    .head :global(.cap) { text-wrap: balance; }
    .chips { flex: 0 1 auto; margin-left: auto; flex-direction: column; flex-wrap: nowrap; align-items: flex-end; }
    .line { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--space-2); }
  }

  /* The plot's area: --plot-h at the least (the grid's height for its size, Reel.svelte), and what the
     card leaves. */
  .chart { position: relative; flex: 1 1 var(--plot-h, 0px); min-height: var(--plot-h, 0px); min-width: 0; }
  .skeleton { position: absolute; inset: 0; border-radius: var(--r-inner); background: var(--surface-2); }
  /* A card with nothing to draw: its sentence in a quiet, outlined place the plot would take. */
  .nodata { position: absolute; inset: 0; display: flex; align-items: center; padding: var(--space-4);
            border: 1.5px dashed var(--border-2); border-radius: var(--r-inner); }
  .nodata p { margin: 0; font: 400 var(--fs-body)/1.45 var(--font-ui); color: var(--ink-1); }

  /* The explanation: the chip's one factual sentence, in a quiet panel, and a note. It keeps
     two lines of room, so a chip with a shorter sentence does not move the plot. */
  .explain { flex: none; display: flex; flex-direction: column; justify-content: center; gap: var(--space-1);
             padding: var(--space-2) var(--space-3); border-radius: var(--r-inner); background: var(--surface-2);
             min-height: calc(2 * 1.4 * var(--fs-small) + 2 * var(--space-2)); }
  .takeaway { margin: 0; font: 400 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .note { margin: 0; font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }

  /* Immersive: the plot alone fills the screen, inset only by the device's safe areas; the reel's own
     overlay names it. */
  .reelcard.immersive { height: 100%; --plot-h: 0px; --card-h: 100%; }
  .reelcard.immersive .inner {
    border-radius: 0; box-shadow: none; gap: 0;
    padding:
      calc(env(safe-area-inset-top) + var(--space-5))
      calc(env(safe-area-inset-right) + var(--space-3))
      calc(env(safe-area-inset-bottom) + var(--space-3))
      calc(env(safe-area-inset-left) + var(--space-3));
  }
  .reelcard.immersive .top, .reelcard.immersive .explain { display: none; }
  .im-detail {
    position: absolute; pointer-events: none; z-index: 3;
    left: calc(env(safe-area-inset-left) + var(--space-3));
    right: calc(env(safe-area-inset-right) + var(--space-3));
    bottom: calc(env(safe-area-inset-bottom) + var(--space-4));
    background: var(--surface); box-shadow: var(--shadow-card);
    border-radius: var(--r-inner); padding: var(--space-2) var(--space-3);
  }
  .im-detail p { margin: 0; font: 400 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-1); }
</style>
