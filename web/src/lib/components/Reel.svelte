<script>
  // The Stats cards, one way on each screen. A phone swipes them one at a time (or arrows along),
  // with where you are, steps to the cards either side and the index above them, and immersive mode
  // when it is held sideways. From 720 px they lay out in a grid under their chapters' headings, with
  // a size control beside the index (Small, Medium, Large) that this browser keeps. Both have the
  // index sheet with "Choose and order", and a deep link (#/stats/<id>) to a card.
  import { tick, untrack } from "svelte";
  import { prefersReducedMotion } from "svelte/motion";
  import { MediaQuery } from "svelte/reactivity";
  import ReelCard from "./ReelCard.svelte";
  import ReelIndex from "./ReelIndex.svelte";
  import SegmentedControl from "./SegmentedControl.svelte";
  import { focalConveyor } from "../attachments/focalConveyor.js";
  import { buildRibbon, ribbonChapters, ribbonIndexOfView } from "../reel/ribbon.js";
  import { IMMERSIVE_QUERY } from "../immersive.js";
  import { cardViews } from "../stats/card.js";
  import {
    STATS_SIZES,
    loadStatsPreferences,
    normalizeStatsPreferences,
    saveStatsPreferences,
  } from "../statsPrefs.js";

  let { snap, initialViewId = null, onviewchange = null } = $props();

  // Phone held sideways → immersive: the active graph fills the screen, all
  // chrome hidden. Flip back to portrait to navigate.
  const landscape = new MediaQuery(IMMERSIVE_QUERY);
  const isImmersive = $derived(landscape.current);
  // One query for both: a phone stays on the reel as it turns, so its cards keep their chips. Two would
  // change one after the other, with a turn of the grid between them.
  const reel = new MediaQuery(`(max-width: 720px), ${IMMERSIVE_QUERY}`);
  const swiped = $derived(reel.current);
  const built = $derived(cardViews(snap));
  let savedPreferences = $state(null);
  $effect(() => {
    if (savedPreferences === null) savedPreferences = loadStatsPreferences(built);
  });
  const preferences = $derived(normalizeStatsPreferences(savedPreferences, built));
  const ribbon = $derived(buildRibbon(
    built,
    preferences.customized
      ? { order: preferences.order, hidden: new Set(preferences.hidden) }
      : null,
  ));
  const chapters = $derived(ribbonChapters(ribbon, preferences.customized));

  const WINDOW = 3; // mount charts within active ± WINDOW

  let active = $state(0);
  let indexOpen = $state(false);
  let detailOpen = $state(false);
  let track = $state();

  // The card in view, for the bar above the cards and the immersive overlays.
  const activeSlot = $derived(ribbon[active]);
  const progress = $derived(ribbon.length > 1 ? (active / (ribbon.length - 1)) * 100 : 0);
  const prevSlot = $derived(ribbon[active - 1] ?? null);
  const nextSlot = $derived(ribbon[active + 1] ?? null);

  const behavior = () => (prefersReducedMotion.current ? "auto" : "smooth");

  // Across only: on a phone too short for a whole card the page keeps its own scroll.
  function centerSlot(i, instant = false) {
    const el = track?.querySelectorAll("[data-reel-card]")[i];
    if (!el) return;
    const left = el.offsetLeft - track.offsetLeft - (track.clientWidth - el.offsetWidth) / 2;
    track.scrollTo({ left, behavior: instant ? "auto" : behavior() });
  }

  // On a wide screen a card goes to the top of the page's own scroll, unless it already starts in the
  // upper part of what shows: the first row on opening stays under its chapter's heading.
  function showInGrid(id, instant = false) {
    const el = document.querySelector(`[data-view="${CSS.escape(id)}"]`);
    if (!el) return;
    const top = el.getBoundingClientRect().top;
    const area = el.closest("main")?.getBoundingClientRect() ?? { top: 0, height: innerHeight };
    if (top >= area.top && top <= area.top + 0.6 * area.height) return;
    el.scrollIntoView({ block: "start", behavior: instant ? "auto" : behavior() });
  }

  // The view this screen last went to or reported, so a hash that names another one is told from the
  // hash this screen wrote itself.
  let shown = null;
  function goTo(id, instant = false) {
    const i = ribbonIndexOfView(ribbon, id);
    if (i < 0) return;
    shown = id;
    if (swiped) {
      centerSlot(i, instant);
      // Mount the centred card's window now: a phone opened sideways on a deep link gave the
      // conveyor no scroll event to find it by, and the card stayed a skeleton.
      if (instant) active = i;
    } else {
      active = i;
      showInGrid(id, instant);
      onviewchange?.(id);
    }
  }

  // The first look, and a hash changed from outside: on to the card it names. A card that is not
  // shown (a hidden one, one that no longer exists) leaves the screen where it is.
  $effect(() => {
    const id = initialViewId;
    if (!ribbon.length || id === shown) return;
    untrack(() => goTo(id, true));
    shown = id;
  });

  // Tell the host which card is centred (it mirrors this into the URL hash), so a refresh or a shared
  // link lands on the same card. After the effect above, so the first look's first card never
  // overwrites the card a deep link names.
  $effect(() => {
    if (!swiped || !activeSlot || shown === null) return;
    shown = activeSlot.id;
    onviewchange?.(activeSlot.id);
  });

  // A window narrowed from the grid to the reel opens on the card it last went to.
  $effect(() => {
    if (!track || shown === null) return;
    untrack(() => {
      const i = ribbonIndexOfView(ribbon, shown);
      if (i >= 0) { centerSlot(i, true); active = i; }
    });
  });

  // On rotation, card widths change, so re-center the card you were on. Only fires when the immersive
  // flag actually flips, not on every swipe. Until it has, the conveyor's reading of the old scroll
  // offset against the new widths is no swipe, and would move the reel to another card.
  let prevImmersive = undefined;
  let rotating = false;
  $effect(() => {
    const im = isImmersive;
    if (prevImmersive === undefined) { prevImmersive = im; return; }
    if (im === prevImmersive) return;
    prevImmersive = im;
    detailOpen = false;
    const keep = untrack(() => active);
    rotating = true;
    tick().then(() => requestAnimationFrame(() => {
      centerSlot(keep, true);
      active = keep;
      requestAnimationFrame(() => { rotating = false; });
    }));
  });

  function jumpToView(id) {
    indexOpen = false;
    goTo(id);
  }
  function settleOn(currentId) {
    const same = () => (currentId ? ribbonIndexOfView(ribbon, currentId) : -1);
    // The grid centres nothing, but a window narrowed to the reel opens on this card.
    if (!swiped) { active = Math.max(0, same()); return; }
    tick().then(() => requestAnimationFrame(() => {
      const i = Math.max(0, same());
      if (ribbon.length) {
        active = i;
        centerSlot(i, true);
      }
    }));
  }
  function applyPreferences(next) {
    const currentId = activeSlot?.id ?? null;
    savedPreferences = next;
    saveStatsPreferences(next);
    settleOn(currentId);
  }
  // The standard order again; the grid keeps its size.
  function resetPreferences() {
    applyPreferences({ ...normalizeStatsPreferences(null, built), size: preferences.size });
  }
  function resize(size) {
    applyPreferences({ ...preferences, size });
  }
  function onTrackClick(event) {
    // A tap on a chart or a control is theirs (a pinned readout, a chip, a link); only a tap on the
    // card around them opens or closes the sentence over a phone held sideways.
    if (event.target?.closest?.(".frame, .cells, button, a, summary, [role='button']")) return;
    if (isImmersive) detailOpen = !detailOpen;
  }
  function onKey(e) {
    if (e.key === "Escape") { indexOpen = false; detailOpen = false; return; }
    // A chip's arrow keys are its own; a sheet keeps its keys to itself.
    if (indexOpen || e.target?.closest?.("[role='radiogroup'], input, textarea, select")) return;
    if (e.key === "i" || e.key === "/") { e.preventDefault(); indexOpen = !indexOpen; return; }
    if (!swiped) return;
    if (e.key === "ArrowRight") { e.preventDefault(); centerSlot(Math.min(active + 1, ribbon.length - 1)); }
    if (e.key === "ArrowLeft") { e.preventDefault(); centerSlot(Math.max(active - 1, 0)); }
    if (e.key === "Home") { e.preventDefault(); centerSlot(0); }
    if (e.key === "End") { e.preventDefault(); centerSlot(ribbon.length - 1); }
  }

  // A step that has nowhere to go stays focusable and says why (UX-017's disabled state).
  const uid = $props.id();
  let reason = $state(null);
  const PREV_REASON = "This is the first chart";
  const NEXT_REASON = "This is the last chart";
  function step(slot, why) {
    if (slot) {
      reason = null;
      centerSlot(ribbonIndexOfView(ribbon, slot.id));
    } else {
      reason = why;
    }
  }
</script>

<svelte:window onkeydown={onKey} />

{#snippet arrow(direction)}
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d={direction === "prev" ? "M15 6l-6 6 6 6" : "M9 6l6 6-6 6"} /></svg>
{/snippet}

{#snippet indexButton()}
  <button type="button" class="index" aria-haspopup="dialog" onclick={() => (indexOpen = true)}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16 M4 12h16 M4 18h16" /></svg>
    Index
  </button>
{/snippet}

<div class="reel-wrap" class:immersive={isImmersive}>
  {#if swiped}
    {#if !isImmersive}
      <div class="reelbar">
        <div class="where" aria-live="polite">
          {#if activeSlot}<h2 class="cat">{activeSlot.cat}</h2>{/if}
          {#if activeSlot}<span class="pos tnum">{active + 1} of {ribbon.length}</span>{/if}
        </div>
        <div class="steps">
          <button type="button" class="step" aria-disabled={prevSlot ? undefined : "true"}
                  aria-label={prevSlot ? `Previous chart, ${prevSlot.title}` : "Previous chart"}
                  aria-describedby={prevSlot ? undefined : `${uid}-prev`}
                  onclick={() => step(prevSlot, PREV_REASON)}
                  onfocus={() => (reason = prevSlot ? null : PREV_REASON)}
                  onblur={() => (reason = null)}>{@render arrow("prev")}</button>
          <button type="button" class="step" aria-disabled={nextSlot ? undefined : "true"}
                  aria-label={nextSlot ? `Next chart, ${nextSlot.title}` : "Next chart"}
                  aria-describedby={nextSlot ? undefined : `${uid}-next`}
                  onclick={() => step(nextSlot, NEXT_REASON)}
                  onfocus={() => (reason = nextSlot ? null : NEXT_REASON)}
                  onblur={() => (reason = null)}>{@render arrow("next")}</button>
          {@render indexButton()}
        </div>
      </div>
      <p class="why" id="{uid}-prev" hidden={reason !== PREV_REASON}>{PREV_REASON}</p>
      <p class="why" id="{uid}-next" hidden={reason !== NEXT_REASON}>{NEXT_REASON}</p>
    {/if}

    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <!-- svelte-ignore a11y_click_events_have_key_events -->
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <!-- role=region + tabindex=0 make the scroll container a focusable, labeled landmark so keyboard users can tab to it and see a focus ring; arrow/Home/End navigation is handled at the window level and does not depend on this focus. The click handler is a progressive enhancement (immersive tap-to-reveal the sentence); keyboard users dismiss the same state with Escape. -->
    <div
      class="track"
      class:immersive={isImmersive}
      bind:this={track}
      role="region"
      tabindex="0"
      aria-label="Stats charts, one at a time: swipe or use the arrow keys"
      onclick={onTrackClick}
      {@attach focalConveyor({ onActive: (i) => { if (!rotating) active = i; }, reducedMotion: prefersReducedMotion.current })}
    >
      {#each ribbon as slot, i (slot.id)}
        <ReelCard
          meta={slot}
          view={snap.views[slot.id]}
          mounted={Math.abs(i - active) <= WINDOW}
          focal={i === active}
          immersive={isImmersive}
          detail={detailOpen && i === active}
        />
      {/each}
    </div>

    {#if isImmersive}
      <div class="im-overlay" aria-hidden="true">
        {#if activeSlot}<div class="im-title">{activeSlot.title}</div>{/if}
        <div class="im-progress"><span style="width:{progress}%"></span></div>
      </div>
    {/if}
  {:else}
    <div class="chapters" data-size={preferences.size}>
      {#each chapters as chapter, c (chapter.cat ?? "order")}
        <section class="chapter" aria-labelledby="{uid}-chapter-{c}">
          <div class="chapter-head">
            <h2 class="chapter-title" id="{uid}-chapter-{c}">{chapter.cat ?? "Your order"}</h2>
            {#if c === 0}
              <div class="tools">
                <SegmentedControl label="Chart size" value={preferences.size} onchange={resize} options={STATS_SIZES} />
                {@render indexButton()}
              </div>
            {/if}
          </div>
          <div class="grid">
            {#each chapter.views as slot (slot.id)}
              <ReelCard meta={slot} view={snap.views[slot.id]} mounted grid />
            {/each}
          </div>
        </section>
      {/each}
    </div>
  {/if}

  <ReelIndex
    bind:open={indexOpen}
    {built}
    {preferences}
    current={swiped ? (activeSlot?.id ?? null) : null}
    onselect={jumpToView}
    onchange={applyPreferences}
    onreset={resetPreferences}
  />
</div>

<style>
  .reel-wrap { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
  /* One card across the page's column, the next a swipe away. Each card is the height the screen has
     room for (--card-h), so the track is as tall as they are and the page does not scroll. */
  .track {
    flex: none; min-height: 0;
    display: flex; gap: var(--space-4); align-items: flex-start;
    overflow-x: auto; overflow-y: hidden;
    scroll-snap-type: x mandatory;
    scrollbar-width: none;
    --reel-card-w: 100%;
    /* Room for the cards' shadow inside the scroll box, which clips it. */
    padding-block: var(--space-1) var(--space-3);
  }
  .track::-webkit-scrollbar { display: none; }
  .track:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-card); }

  /* Where you are, the steps to the charts either side, and the index. */
  .reelbar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3);
             padding: 0 0 var(--space-2); min-width: 0; }
  .where { margin: 0; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .cat { margin: 0; font: 700 var(--fs-ui)/1.2 var(--font-ui); color: var(--ink-0); white-space: nowrap; overflow: hidden;
         text-overflow: ellipsis; }
  .pos { font: 500 var(--fs-meta)/1.2 var(--font-ui); color: var(--ink-2); }
  .steps { flex: 0 0 auto; display: flex; align-items: center; gap: var(--space-2); }
  .step, .index {
    height: 44px; display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2);
    border: 1.5px solid var(--border-control); border-radius: var(--r-control); background: var(--surface);
    color: var(--ink-0); cursor: pointer; touch-action: manipulation;
  }
  .step { width: 44px; padding: 0; }
  .index { padding: 0 var(--space-4) 0 var(--space-3); font: 600 var(--fs-ui) var(--font-ui); }
  .step:hover:not([aria-disabled="true"]), .index:hover { background: var(--surface-2); }
  .step:focus-visible, .index:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .step[aria-disabled="true"] { cursor: default; background: var(--surface-2); color: var(--ink-3); border-color: transparent; }
  .step svg, .index svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2;
                          stroke-linecap: round; stroke-linejoin: round; }
  .index svg { width: 18px; height: 18px; stroke-width: 1.8; }
  /* Why a step cannot go: over the card's corner, so saying so never moves the card or scrolls the page. */
  .why { position: absolute; z-index: 3; top: var(--space-7); right: 0; margin: 0; padding: var(--space-1) var(--space-2);
         border-radius: var(--r-tag); background: var(--surface-2); font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-1); }
  .why[hidden] { display: none; }

  /* A wide screen: the same cards in a grid, the chapters as headings. The size control sets a card's least
     width and its plot's height, and the grid fits as many across as the width holds (the owner, 12-13: use
     the full width): Small at least 416 px and at most six across, the most cards a chapter holds (three
     from 1600 px, two at 1280, DESIGN.md "Desktop"; six at 3440), Medium half the row up to 640 px (two up
     to about 1600 px of grid, four at 3440), Large the whole row up to 1200 px (one, two from about 2400 px
     of grid). A track never asks more than the row, so a card never runs past a narrow window; the extra
     pixel keeps one more from fitting where the count is a cap. The grid takes the whole width, as the top bar does (desk.js), so its
     edges are the title's and Sync's on any screen. A card wide enough sets its chips beside its title
     (ReelCard.svelte). Text and marks keep their size: a plot draws in CSS px (Frame.svelte). */
  .chapters { --grid-track: max(min(416px, 100%), calc((100% - 6 * var(--space-4)) / 7 + 1px)); --plot-h: 260px;
              display: flex; flex-direction: column; gap: var(--space-5); width: 100%; }
  .chapters[data-size="medium"] { --grid-track: max(min(416px, 100%), min(calc(50% - var(--space-4) / 2 - 1px), 640px));
                                  --plot-h: 360px; }
  .chapters[data-size="large"] { --grid-track: min(100%, 1200px); --plot-h: 480px; }
  .chapter-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--space-3);
                  min-height: 44px; margin-bottom: var(--space-2); }
  .chapter-title { margin: 0; font: 700 var(--fs-lead)/1.2 var(--font-ui); color: var(--ink-0); }
  .tools { display: flex; align-items: center; gap: var(--space-3); margin-left: auto; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(var(--grid-track), 1fr)); gap: var(--space-4);
          align-items: stretch; }

  /* Immersive: full-bleed graph pager, no gutters, no scrollbar. */
  .track.immersive {
    flex: 1;
    align-items: stretch;
    --reel-card-w: 100vw;
    gap: 0;
    padding: 0;
  }

  .im-overlay { position: absolute; inset: 0; pointer-events: none; z-index: 2; }
  .im-title {
    position: absolute;
    top: calc(env(safe-area-inset-top) + var(--space-1));
    left: calc(env(safe-area-inset-left) + var(--space-3));
    right: calc(env(safe-area-inset-right) + var(--space-3));
    font: 700 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-1);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .im-progress {
    position: absolute;
    left: calc(env(safe-area-inset-left) + var(--space-3));
    right: calc(env(safe-area-inset-right) + var(--space-3));
    bottom: calc(env(safe-area-inset-bottom) + var(--space-1));
    height: 2px; background: var(--border-1); border-radius: var(--r-control);
  }
  .im-progress span { display: block; height: 100%; background: var(--ink-2); border-radius: var(--r-control); }
</style>
