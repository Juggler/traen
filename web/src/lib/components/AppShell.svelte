<script>
  import { MediaQuery } from "svelte/reactivity";
  import SideNav from "./SideNav.svelte";
  import BottomNav from "./BottomNav.svelte";
  import TopBar from "./TopBar.svelte";
  import PullToRefresh from "./PullToRefresh.svelte";
  import { IMMERSIVE_QUERY } from "../immersive.js";
  import { GRID_QUERY } from "../gridView.js";
  import { DESK_QUERY, deskColumn } from "../desk.js";
  import { keyboard } from "../keyboard.svelte.js";
  // `screen`: App's name for what is on show (the page, or an opened session, activity or the activity list).
  let { active, onselect, title, meta, back = null, body, withPlan = false, screen = null } = $props();

  // Phone-in-landscape on Stats → immersive: strip all chrome so the graph
  // owns the screen (the reel is the mobile Stats presentation). Every other
  // tab keeps its nav.
  const landscape = new MediaQuery(IMMERSIVE_QUERY);
  const immersive = $derived(active === "stats" && landscape.current);
  // The width of the screen's column on a wide screen, which the top bar takes too, so Back, the title and
  // Sync line up with the content's edges (desktop review 2026-12-02; DESIGN.md, "Desktop"; desk.js holds
  // each screen's width). The Calendar's grid of four weeks (from 1360 px, D220) is not `columned` (no
  // scrollbar gutter on both edges): at 1360 px it fills the width, and every pixel goes to its days.
  const wideGrid = new MediaQuery(GRID_QUERY);
  const desk = new MediaQuery(DESK_QUERY);
  const shown = $derived(screen ?? active);
  const grid = $derived(shown === "calendar" && wideGrid.current);
  const column = $derived(deskColumn(shown, { desk: desk.current, grid }));
  // The Coach screen is a chat: the window's height on every width, its own scroller inside it and its
  // composer at the foot (DESIGN.md, "Coach"). While a phone's keyboard is up (keyboard.svelte.js) the
  // tab bar steps aside, and on iOS the screen takes the visible part's height and place over the page.
  const chat = $derived(shown === "coach");
  const typing = $derived(chat && keyboard.open);
</script>
<div class="shell" class:immersive class:chat class:typing class:columned={!!column && !grid}
     style={column ? `--column: ${column}` : undefined}
     style:height={typing && keyboard.height ? `${keyboard.height}px` : null}
     style:transform={typing && keyboard.top ? `translateY(${keyboard.top}px)` : null}>
  {#if !immersive}<SideNav {active} {onselect} {withPlan} />{/if}
  <div class="main">
    <!-- Immersive stats owns its gestures (the reel), and the chat scrolls inside itself, so the
         pull-to-refresh layer mounts only on the document-scrolled views. -->
    <!-- The bar sits in a box with the content's gutters, so its edges are the content's (see .bar). -->
    {#if !immersive}<div class="bar"><TopBar {title} {meta} {back} /></div>{#if !chat}<PullToRefresh />{/if}{/if}
    <main class="content" class:immersive>{@render body()}</main>
  </div>
  {#if !immersive && !typing}<BottomNav {active} {onselect} {withPlan} />{/if}
</div>
<style>
  .shell { display: flex; height: 100vh; height: 100dvh; overflow: hidden; background: var(--app-bg); }
  /* min-height: 0 — on mobile the shell is a column flex; without it .main
     can't shrink below its content and the column overflows the viewport. */
  .main { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .content { flex: 1; min-height: 0; display: flex; flex-direction: column; padding: 26px; overflow-y: auto; }
  /* A gutter on both edges keeps a centred column where the top bar centres its own, scrollbar or not.
     The bar's box takes the same gutters (a stable gutter needs overflow other than visible), so when a
     column is wider than the room both shrink alike and Back, the title, Sync and the hairline keep to
     the content's edges; without it the bar ran a scrollbar's width wider on each side (12-11). A
     screen that takes the whole width (Stats, the Calendar's grid) keeps one gutter, at the scrollbar's
     edge, in both boxes: its content scrolls, and the bar ran past it by the scrollbar's width on the
     right (read back on the owner's PC, 12-11). */
  .columned .content { scrollbar-gutter: stable both-edges; }
  @media (min-width: 721px) {
    /* The scroller holds what is absolute inside it (a screen-reader label, `.sr`, with no positioned
       ancestor), so nothing in the content stretches the window into a second scrollbar (12-12). */
    .content { position: relative; }
    .content:not(.immersive) { scrollbar-gutter: stable; }
    .bar { overflow: hidden; scrollbar-gutter: stable; }
    .columned .content, .columned .bar { scrollbar-gutter: stable both-edges; }
  }
  .shell.immersive { height: 100dvh; }
  /* The chat's content box holds the Coach screen's own scroller (its gutters are that scroller's). */
  .shell.chat .content { padding: 0; overflow: hidden; scrollbar-gutter: auto; }
  .content.immersive { padding: 0; overflow: hidden; }
  @media (max-width: 720px) {
    .shell { flex-direction: column; height: auto; min-height: 100vh; min-height: 100dvh; overflow: visible; }
    /* The chat on a phone: the window's height, its foot clear of the tab bar (52 px tall, its hairline, its
       bottom padding), or, with the keyboard up and the bar gone, on the keyboard. */
    .shell.chat { height: 100vh; height: 100dvh; min-height: 0; overflow: hidden; }
    .shell.chat .content { padding: 0 0 calc(53px + max(2px, env(safe-area-inset-bottom))); }
    .shell.chat.typing .content { padding-bottom: 0; }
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
