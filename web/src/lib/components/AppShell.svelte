<script>
  import { MediaQuery } from "svelte/reactivity";
  import SideNav from "./SideNav.svelte";
  import BottomNav from "./BottomNav.svelte";
  import TopBar from "./TopBar.svelte";
  import PullToRefresh from "./PullToRefresh.svelte";
  import { IMMERSIVE_QUERY } from "../immersive.js";
  let { active, onselect, title, meta, back = null, body, withPlan = false } = $props();

  // Phone-in-landscape on Stats → immersive: strip all chrome so the graph
  // owns the screen (the reel is the mobile Stats presentation). Every other
  // tab keeps its nav.
  const landscape = new MediaQuery(IMMERSIVE_QUERY);
  const immersive = $derived(active === "stats" && landscape.current);
</script>
<div class="shell" class:immersive>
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
