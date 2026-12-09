<script>
  import { MediaQuery } from "svelte/reactivity";
  import SideNav from "./SideNav.svelte";
  import BottomNav from "./BottomNav.svelte";
  import TopBar from "./TopBar.svelte";
  import PullToRefresh from "./PullToRefresh.svelte";
  import { IMMERSIVE_QUERY } from "../immersive.js";
  import { GRID_QUERY } from "../gridView.js";
  // `calendar`: the Calendar is the screen on show (no session or activity opened over it).
  let { active, onselect, title, meta, back = null, body, withPlan = false, calendar = false } = $props();

  // Phone-in-landscape on Stats → immersive: strip all chrome so the graph
  // owns the screen (the reel is the mobile Stats presentation). Every other
  // tab keeps its nav.
  const landscape = new MediaQuery(IMMERSIVE_QUERY);
  const immersive = $derived(active === "stats" && landscape.current);
  // The width of the screen's column on a wide screen, which the top bar takes too, so Back, the title and
  // Sync line up with the content's edges (desktop review 2026-12-02): Profile's pages are 1040 px, Stats
  // uses the whole width, and the Calendar where it is the grid of four weeks (from 1360 px, the desktop
  // calendar's D1) the grid's own 1840 px; every other screen (and a session or activity opened from one)
  // reads at 640. The grid is not `columned` (no scrollbar gutter on both edges): at 1360 px it fills the
  // width, and every pixel goes to its days.
  const wideGrid = new MediaQuery(GRID_QUERY);
  const grid = $derived(calendar && wideGrid.current);
  const column = $derived(active === "stats" ? null : grid ? "1840px" : active === "profile" ? "1040px" : "640px");
</script>
<div class="shell" class:immersive class:columned={!!column && !grid} style={column ? `--column: ${column}` : undefined}>
  {#if !immersive}<SideNav {active} {onselect} {withPlan} />{/if}
  <div class="main">
    <!-- Immersive stats owns its gestures (the reel), so the pull-to-refresh layer mounts only on
         the document-scrolled views. -->
    {#if !immersive}<TopBar {title} {meta} {back} /><PullToRefresh />{/if}
    <main class="content" class:immersive>{@render body()}</main>
  </div>
  {#if !immersive}<BottomNav {active} {onselect} {withPlan} />{/if}
</div>
<style>
  .shell { display: flex; height: 100vh; height: 100dvh; overflow: hidden; background: var(--app-bg); }
  /* min-height: 0 — on mobile the shell is a column flex; without it .main
     can't shrink below its content and the column overflows the viewport. */
  .main { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .content { flex: 1; min-height: 0; display: flex; flex-direction: column; padding: 26px; overflow-y: auto; }
  /* A gutter on both edges keeps a centred column where the top bar centres its own, scrollbar or not. */
  .columned .content { scrollbar-gutter: stable both-edges; }
  .shell.immersive { height: 100dvh; }
  .content.immersive { padding: 0; overflow: hidden; }
  @media (max-width: 720px) {
    .shell { flex-direction: column; height: auto; min-height: 100vh; min-height: 100dvh; overflow: visible; }
    .content {
      overflow: visible;
      padding:
        16px
        calc(16px + env(safe-area-inset-right))
        calc(64px + env(safe-area-inset-bottom))
        calc(16px + env(safe-area-inset-left));
    }
  }
</style>
