<script>
  // One item in a day of the Calendar's grid (the desktop calendar's D4): a planned session, or an
  // activity no session claimed. A quiet card on the grid's sheet, as the desktop's mockup draws one
  // (DESIGN.md, "Desktop"): a light edge, the inner radius, no shadow, its title naming it as every card's
  // does, and the control's edge (3:1) under the pointer; a thin left edge in its state's colour once it
  // has one (done, partial or modified, missed). Its sport's glyph in a column of its own, the title
  // beside it on up to three lines, then its figures (gridView.js's `tileFigures`, `activityFigures`)
  // as lines of whole items: a line wraps between its items, never inside one, and an item that moves
  // to the next line leaves its separator behind, so no figure is ever cut. A screen reader hears the
  // title, the sport, each figure and the state apart. Then its state, a mark and a
  // word (the phone's: Done, Partial, Modified, Missed; Unplanned or Standing, in the quiet ink, for an
  // activity); planned and today's say nothing. Done is the done surface, as Today's card; a missed
  // session's title is the quiet ink. `selected` is the session open in the side sheet: the panel
  // colour and the accent's edge, as the phone's selected row was, no glow. With no `onopen` (an
  // activity the device did not record) it is not a control, and its edge is decorative.
  import SportGlyph from "./SportGlyph.svelte";
  import StateMark from "./StateMark.svelte";
  import { SPORT_LABEL } from "../words.js";

  let {
    sport, title, lines = [], mark = null, word = "", quiet = false, done = false, missed = false, selected = false,
    onopen = null, describedby = null, ...data
  } = $props();
  const glyph = $derived(["run", "bike", "swim", "strength"].includes(sport) ? sport : "other");
</script>

{#snippet inner()}
  <span class="head">
    <span class="glyph"><SportGlyph sport={glyph} size={16} bare muted={quiet} /></span>
    <span class="title">{title}</span><span class="sr">{`, ${SPORT_LABEL[sport] ?? SPORT_LABEL.other}`}</span>
  </span>
  {#each lines as line, i (i)}
    <span class="line"><span class="items">{#each line as item, j (j)}<span class="it tnum" class:lead={i === 0 && j === 0}><span class="sr">{", "}</span>{item}</span>{/each}</span></span>
  {/each}
  {#if word}<span class="st {mark ?? ''}" class:quiet>{#if mark}<StateMark {mark} />{/if}<span class="sr">{", "}</span>{word}</span>{/if}
{/snippet}

{#if onopen}
  <button type="button" class="tile {mark ?? ''}" class:done class:missed class:selected class:quiet
          aria-current={selected ? "true" : undefined} aria-describedby={describedby ?? undefined} {...data}
          onclick={onopen}>{@render inner()}</button>
{:else}
  <div class="tile still {mark ?? ''}" class:quiet {...data}>{@render inner()}</div>
{/if}

<style>
  .tile { position: relative; display: flex; flex-direction: column; gap: 2px; width: 100%; min-width: 0;
          padding: var(--space-2) calc(var(--space-2) - 2px) var(--space-2) calc(var(--space-2) + 2px);
          border: 1px solid var(--border-2); border-radius: var(--r-inner); background: var(--surface);
          text-align: left; color: var(--ink-1); font: 500 var(--fs-meta)/1.3 var(--font-ui); }
  button.tile { cursor: pointer; }
  button.tile:hover { border-color: var(--border-control); }
  button.tile:hover .title { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  button.tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* An activity the device did not record opens nothing: its edge only draws it, the sheet's hairline. */
  .tile.still { border-color: var(--border-1); }
  /* The state's thin edge: done green, partial and modified amber, missed red (never alone: its word). */
  .tile.done, .tile.partial, .tile.modified, .tile.missed { border-left-width: 3px; padding-left: var(--space-2); }
  .tile.done { border-left-color: var(--done); }
  .tile.partial, .tile.modified { border-left-color: var(--partial); }
  .tile.missed { border-left-color: var(--missed); }
  /* Done: the done surface, as Today's card. */
  .tile.done:not(.quiet):not(.selected) { background: var(--done-surface); }
  /* The session open in the sheet: the panel colour and the accent's edge. */
  .tile.selected { background: var(--surface-2); border-left-width: 3px; border-left-color: var(--accent);
                   padding-left: var(--space-2); }

  /* The glyph in its own column, the title beside it on up to three lines. */
  .head { display: flex; align-items: flex-start; gap: var(--space-1); min-width: 0; margin-bottom: 2px; }
  .glyph { flex: 0 0 auto; display: inline-flex; padding-top: 1px; }
  /* A word breaks only where it cannot fit a line of its own. */
  .title { min-width: 0; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden;
           font: 600 var(--fs-small)/1.25 var(--font-ui); color: var(--ink-0); overflow-wrap: break-word;
           text-wrap: pretty; }
  /* Under 1500 px a day is about 110 px: the title a size down, so a word such as "Endurance" keeps its line. */
  @media (max-width: 1499px) { .title { font-size: var(--fs-meta); } }
  .quiet .title { font-weight: 500; color: var(--ink-1); }
  .missed .title { color: var(--ink-2); }

  /* A line of whole items. Each item opens with its separator in the space a negative margin gives it;
     the line clips that space, so the item that starts a line shows no separator, and an item that does
     not fit goes whole to the next line. */
  .line { display: block; overflow: hidden; color: var(--ink-2); }
  .items { display: flex; flex-wrap: wrap; margin-left: calc(-1 * var(--space-4)); }
  .it { flex: 0 0 auto; white-space: nowrap; padding-left: var(--space-4); }
  .it::before { content: "·" / ""; display: inline-block; width: var(--space-4); margin-left: calc(-1 * var(--space-4));
                text-align: center; color: var(--ink-3); }
  /* The time, first of the figures and in ink. */
  .it.lead { font-weight: 600; color: var(--ink-1); }
  .missed .it.lead { color: var(--ink-2); }

  /* The state: a mark and a word, the word in the state's colour where it clears 4.5:1. */
  .st { display: inline-flex; align-items: center; gap: var(--space-1); margin-top: 2px; font-weight: 600; color: var(--ink-1); }
  .st.done { color: var(--done-ink); }
  .st.partial, .st.modified { color: var(--partial); }
  .st.missed { color: var(--missed); }
  /* An activity's word is context, not the plan's own state: the quiet ink beside the done mark. */
  .st.quiet { font-weight: 500; color: var(--ink-2); }
  /* On the panel colour the amber word misses 4.5:1: it takes ink, and the mark keeps the colour. */
  .selected .st.partial, .selected .st.modified { color: var(--ink-1); }
</style>
