<script>
  // The opened session's card (m003 FEAT-002, UX-003, UX-004, TASK-011), drawn by the Session screen
  // (SessionDetail), which decides its words: its date line and small print (`eyebrow`, `details`:
  // parts that break only between themselves), its status under the title (`badge`), its key figures
  // beside the photo (`figures`), a full-width row between the top and the profile (`lead`, the main
  // set), and the intensity profile at full size. The photo is half the card's width, of a fixed
  // height so a long title runs on beside and below it instead of stretching it, and the figures stay
  // the largest text on the card. Without a photo the card keeps its silhouette: the photo's corner
  // becomes a quiet sweep with its contour lines, drawn in a column of its own so it never sits under
  // text, and the figures sit in a row.
  import { displayTitle } from "../words.js";
  import { mainSegment } from "../intensityProfile.js";
  import IntensityProfile from "./IntensityProfile.svelte";
  import Parts from "./Parts.svelte";
  import PhotoFrame from "./PhotoFrame.svelte";

  let { session, photo = null, eyebrow = [], details = [], badge = null, figures, lead = null } = $props();

  const profile = $derived(session?.preview ?? session?.structure);
  // The main effort's threshold, which the profile draws as its reference line once it resolves.
  const target = $derived(mainSegment(profile?.steps)?.target ?? null);
</script>

<article class="hero" aria-labelledby="hero-{session.id}">
  <div class="top" class:nophoto={!photo}>
    <div class="text">
      <p class="eyebrow"><Parts parts={eyebrow} /></p>
      <h2 class="title" id="hero-{session.id}">{displayTitle(session.title)}</h2>
      {#if badge}<div class="badge">{@render badge()}</div>{/if}
      <div class="figs">{@render figures()}</div>
      {#if details.length}<p class="details"><Parts parts={details} /></p>{/if}
    </div>
    {#if photo}
      <div class="photo"><PhotoFrame {photo} eager sizes="(max-width: 720px) 50vw, 320px" /></div>
    {:else}
      <svg class="sweep" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path class="fill" d="M100,0 H22 A78,78 0 0 0 100,78 Z" />
        {#each [12, 6, 0] as r (r)}<path class="arc" d="M{r},0 A{100 - r},{100 - r} 0 0 0 100,{100 - r}" />{/each}
      </svg>
    {/if}
  </div>

  {#if lead}<div class="pad">{@render lead()}</div>{/if}
  <div class="pad">
    <IntensityProfile steps={profile?.steps ?? []} unresolved={profile?.profile_unresolved ?? null} sport={session.sport}
                      threshold={target && !target.is_relative ? target.threshold : null} />
  </div>
</article>

<style>
  .hero { position: relative; overflow: hidden; display: flex; flex-direction: column; gap: var(--space-4);
          padding-bottom: var(--space-5); background: var(--surface); border-radius: var(--r-hero);
          box-shadow: var(--shadow-card); }
  .top { display: grid; grid-template-columns: minmax(0, 1fr) 50%; }
  .top.nophoto { grid-template-columns: minmax(0, 1fr) 30%; }
  .text { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0;
          padding: var(--space-5) var(--space-3) 0 var(--space-5); }
  .eyebrow { margin: 0; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .title { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
           letter-spacing: -0.005em; color: var(--ink-0); text-wrap: balance; overflow-wrap: anywhere; }
  .figs { display: flex; flex-direction: column; gap: var(--space-3); padding-top: var(--space-2); }
  /* Without a photo the figures sit side by side, and wrap when narrow. */
  .nophoto .figs { flex-direction: row; flex-wrap: wrap; column-gap: var(--space-5); row-gap: var(--space-3); }
  .details { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .pad { margin: 0; padding: 0 var(--space-5); }
  .badge { display: flex; }
  /* UX-005 holds the photo to a quarter of the first viewport. */
  .photo { align-self: start; height: clamp(232px, 62vw, 288px); min-height: 0; }
  .sweep { display: block; width: 100%; height: clamp(148px, 40vw, 196px); }
  .sweep .fill { fill: var(--surface-2); }
  .sweep .arc { fill: none; stroke: var(--border-2); stroke-width: 1; vector-effect: non-scaling-stroke; }
</style>
