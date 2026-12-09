<script>
  // The Calendar's route. From 1360 px it is the grid of four weeks (CalendarGridPage, the desktop
  // calendar's D1); below, the phone's one week at a time (CalendarWeekPage), whatever the device. Each
  // makes its own read, so only the one on show reads, and both keep one address (`weekNav.start`).
  import { MediaQuery } from "svelte/reactivity";
  import CalendarGridPage from "./CalendarGridPage.svelte";
  import CalendarWeekPage from "./CalendarWeekPage.svelte";
  import { GRID_QUERY } from "../gridView.js";

  let { refreshVersion = 0, onread = () => {} } = $props();
  const wide = new MediaQuery(GRID_QUERY);
</script>

{#if wide.current}
  <CalendarGridPage {refreshVersion} {onread} />
{:else}
  <CalendarWeekPage {refreshVersion} {onread} />
{/if}
