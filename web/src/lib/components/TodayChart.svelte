<script>
  // One Stats card on a wide Today (DESIGN.md, "Desktop"): the same card as Stats' grid draws (ReelCard), from
  // the same read (App's `/api/snapshot`), as a glance: no chips, the sport, measure and range Stats last kept
  // for it (the choice is kept by the view's id), and "Open in Stats" to that card, where the chips are; its plot
  // a little lower than Stats' Small size. Until the read lands its place holds still, as tall as the card will be.
  import ReelCard from "./ReelCard.svelte";
  import { goTo } from "../routes.js";
  import { isCard } from "../stats/card.js";
  import { VIEWS } from "../views.js";

  let { id, snap = null } = $props();
  const meta = $derived(VIEWS.find((v) => v.id === id));
  const view = $derived(snap?.views?.[id]);
</script>

{#if meta && isCard(view)}
  <div class="todaychart"><ReelCard {meta} {view} mounted grid open={() => goTo({ kind: "stats", viewId: id })} /></div>
{:else}
  <div class="card hold" aria-hidden="true"></div>
{/if}

<style>
  /* The plot's least height; the card is as tall as its words and plot (its `.inner` takes 100% of nothing). */
  .todaychart { --plot-h: 220px; min-width: 0; }
  .hold { height: 416px; }
</style>
