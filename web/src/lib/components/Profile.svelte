<script>
  // The Profile's overview, a card for each thing (DESIGN.md, principle 1): what the athlete trains for, what they can do
  // when and their body as it stands; then what they say of themselves, their limits and preferences and what they train
  // with, and their injuries and illnesses, which the coach keeps. Each but the last is changed where it stands. The
  // payload is `ProfilePayload` (traen/pages/dashboard/profile.py), the shoes their own beside it.
  import BodyCard from "./BodyCard.svelte";
  import EntriesCard from "./EntriesCard.svelte";
  import GoalsCard from "./GoalsCard.svelte";
  import InjuriesCard from "./InjuriesCard.svelte";
  import MyWeekCard from "./MyWeekCard.svelte";
  import Shoes from "./Shoes.svelte";
  import { EQUIPMENT, LIMITS } from "../ownProfile.js";
  let { profile, shoes = null } = $props();
</script>

<div class="page">
  <div class="cols">
    {#if !profile}
      <p class="serif empty">Your athlete profile is not set up yet.</p>
    {:else}
      <div class="col">
        <GoalsCard {profile} />
        {#if profile.my_week}<MyWeekCard {profile} />{/if}
        <BodyCard {profile} />
      </div>
    {/if}

    <div class="col">
      {#if profile?.entries}<EntriesCard card={LIMITS} entries={profile.entries} today={profile.today} />{/if}
      <!-- Always reachable, profile or not: the athlete's running shoes and how far each has run (WP45). -->
      <EntriesCard card={EQUIPMENT} entries={profile?.entries ?? null} today={profile?.today}>
        {#snippet first()}<Shoes card={shoes} />{/snippet}
      </EntriesCard>
      {#if profile}<InjuriesCard injuries={profile.injuries ?? []} today={profile.today} />{/if}
    </div>
  </div>
</div>

<style>
  .empty { padding: 40px; max-width: 44ch; }
  /* width: 100% pins this flex-item page root to its container; an auto cross-margin
     otherwise fit-content-sizes it and a wide descendant overflows the viewport on
     WebKit (see Today.svelte .page for the full rationale). */
  .page { width: 100%; max-width: 1040px; margin: 0 auto; min-width: 0; container-type: inline-size; }
  /* The screen's cards 16 px apart in one column, and from an 880 px page in two stacks (DESIGN.md, "Desktop"),
     keyed on the page's own width: what the athlete trains for, their week and their body, then what they say of
     themselves and their injuries, so the order down the columns is the phone's. */
  .cols, .col { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  @container (min-width: 880px) {
    .cols { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-5); align-items: start; }
  }
</style>
