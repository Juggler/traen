<script>
  // The Profile's settings (`#/profile/settings`): the Garmin connection, this phone's notifications and the
  // athlete's line to the people building the app. None of it needs the Profile's own read.
  import GarminCard from "./GarminCard.svelte";
  import Notifications from "./Notifications.svelte";
  let { onsuggest = null } = $props();
</script>

<div class="page">
  <!-- The route traen syncs Garmin through, and the athlete's Garmin key,
       pasted here once a year. -->
  <GarminCard />

  <!-- This phone's push notifications, for a check-in Claude
       adds and a change to the training plan. -->
  <Notifications />

  <!-- The athlete's line to the people building the app. -->
  <button class="suggestcard" type="button" onclick={() => onsuggest?.()} aria-label="Submit a suggestion">
    <span class="scicon" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
      </svg>
    </span>
    <span class="sctext">
      <span class="sctitle">Submit a suggestion</span>
      <span class="scsub">Report a bug or suggest an improvement</span>
    </span>
    <svg class="scarrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  </button>
</div>

<style>
  .page { width: 100%; max-width: 1040px; margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-4); }

  /* A card like every other: the card's shadow, never a line around it (app.css, `.card`). */
  .suggestcard { display: flex; align-items: center; gap: 13px; width: 100%; text-align: left;
                 background: var(--surface); border: none; border-radius: var(--r-card); box-shadow: var(--shadow-card);
                 padding: var(--space-4) var(--space-5); cursor: pointer; }
  .suggestcard:hover { background: var(--surface-2); }
  .suggestcard:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* Orange marks the screen's one action (DESIGN.md): the suggestion's icon and arrow are ink. */
  .scicon { width: 34px; height: 34px; flex: 0 0 auto; border-radius: 9px; display: grid; place-items: center;
            background: var(--surface-2); color: var(--ink-1); }
  .scicon svg { width: 18px; height: 18px; }
  .sctext { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .sctitle { font: 700 14px var(--font-ui); color: var(--ink-0); }
  .scsub { font: 500 12px var(--font-ui); color: var(--ink-2); }
  /* A row that opens a page ends in a chevron, as Plan's weeks do. */
  .scarrow { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2;
             stroke-linecap: round; stroke-linejoin: round; }
  .suggestcard:hover .scarrow { stroke: var(--ink-1); }
</style>
