<script>
  // Stats: the cards (DESIGN.md, "The card"): one at a time, swiped, on a phone; in a grid under their
  // chapters on a wide screen, where the grid's size control sets the plots' height (Reel.svelte).
  //
  // A phone's card is exactly as tall as its screen has room for, so the page does not scroll. --card-h
  // is the viewport less what stands above and below a card, 208 px: the top bar 60, the page's padding
  // 16, the bar above the cards 52, the track's own padding 16, and the 64 the page keeps for the bottom
  // navigation. A card's plot takes what the card's words leave. On a phone too short for that the card
  // keeps its least height, which still holds the personal bests' five rows, and the page scrolls.
  //
  // Loaded on demand from App.svelte, so Stats' code is never in an athlete's first load (ARCH-017).
  import { contentRendered } from "../navigationTiming.js";
  import { MediaQuery } from "svelte/reactivity";
  import Reel from "./Reel.svelte";
  import { IMMERSIVE_QUERY } from "../immersive.js";

  let { snap, fresh = true, initialViewId = null, onviewchange = null } = $props();
  $effect(() => { if (snap) contentRendered("stats", fresh); });

  const landscape = new MediaQuery(IMMERSIVE_QUERY);
</script>

<div class="stats" class:immersive={landscape.current}>
  <Reel {snap} {initialViewId} {onviewchange} />
</div>

<style>
  .stats { flex: 1 0 auto; display: flex; flex-direction: column; width: 100%; min-width: 0; }
  @media (max-width: 720px) {
    .stats { --card-h: max(480px, calc(100svh - 208px - env(safe-area-inset-top) - env(safe-area-inset-bottom))); }
  }
  /* A phone held sideways: the screen is the chart's, so the page may not grow past it. */
  .stats.immersive { flex: 1 1 0; min-height: 0; }
</style>
