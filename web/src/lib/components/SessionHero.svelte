<script>
  // The opened session's card (m003 FEAT-002, UX-003, UX-004, TASK-011), drawn by the Session screen
  // (SessionDetail), which decides its words: its date line and small print (`eyebrow`, `details`:
  // parts that break only between themselves), its status under the title (`badge`), its key figures
  // (`figures`), a full-width row between the top and the profile (`lead`, the main set), and the
  // intensity profile at full size.
  //
  // The photo floats in the card's top-right corner, under half the card wide and of a fixed height, and
  // the text flows around its curve (`shape-outside` on the same ellipse the crop cuts, held a space-4
  // clear of it), so a long title runs on under the curve instead of down a narrow column, and the
  // figures sit side by side wherever the curve leaves them room (UI review 2026-12-02: a six-line
  // title in a column). The figures stay the largest text on the card. Without a photo the card keeps
  // its silhouette: the corner becomes a quiet sweep with its contour lines, floated the same way, so
  // it never sits under text.
  //
  // The profile is left out when it would only repeat the session's one step (a single step without a
  // target, `repeatsTheStep`), and the main effort's target is not said again under it when the
  // main-set row (`lead`) states it.
  import { displayTitle } from "../words.js";
  import { mainSegment, repeatsTheStep } from "../intensityProfile.js";
  import IntensityProfile from "./IntensityProfile.svelte";
  import Parts from "./Parts.svelte";
  import PhotoFrame from "./PhotoFrame.svelte";

  let { session, photo = null, eyebrow = [], details = [], badge = null, figures, lead = null } = $props();

  const profile = $derived(session?.preview ?? session?.structure);
  // The main effort's threshold, which the profile draws as its reference line once it resolves.
  const target = $derived(mainSegment(profile?.steps)?.target ?? null);
  const drawn = $derived(!!profile?.profile_unresolved
    || ((profile?.steps?.length ?? 0) > 0 && !repeatsTheStep(profile.steps)));
</script>

<article class="hero" aria-labelledby="hero-{session.id}">
  <div class="top">
    {#if photo}
      <div class="photo"><PhotoFrame {photo} eager contours={2} sizes="(max-width: 720px) 44vw, 280px" /></div>
    {:else}
      <svg class="sweep" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path class="fill" d="M100,0 H22 A78,78 0 0 0 100,78 Z" />
        {#each [12, 6, 0] as r (r)}<path class="arc" d="M{r},0 A{100 - r},{100 - r} 0 0 0 100,{100 - r}" />{/each}
      </svg>
    {/if}
    <div class="text">
      <p class="eyebrow"><Parts parts={eyebrow} /></p>
      <h2 class="title" id="hero-{session.id}">{displayTitle(session.title)}</h2>
      {#if badge}<div class="badge">{@render badge()}</div>{/if}
      <div class="figs">{@render figures()}</div>
      {#if details.length}<p class="details"><Parts parts={details} /></p>{/if}
    </div>
  </div>

  {#if lead}<div class="pad">{@render lead()}</div>{/if}
  {#if drawn}
    <div class="pad">
      <IntensityProfile steps={profile?.steps ?? []} unresolved={profile?.profile_unresolved ?? null} sport={session.sport}
                        threshold={target && !target.is_relative ? target.threshold : null} showTarget={!lead} />
    </div>
  {/if}
</article>

<style>
  .hero { position: relative; overflow: hidden; display: flex; flex-direction: column; gap: var(--space-4);
          padding-bottom: var(--space-5); background: var(--surface); border-radius: var(--r-hero);
          box-shadow: var(--shadow-card); }
  /* Holds the floated corner, so what follows starts below the photo when the text is shorter. */
  .top { display: flow-root; }
  /* UX-005 holds the photo to a quarter of the first viewport. Under half the card wide and not much
     taller than the title's first lines, so the curve opens while the title is still running and a long
     one widens under it. The text keeps a space-4 off the curve, clear of the two contour lines drawn
     outside it. */
  .photo { float: right; width: 44%; height: clamp(208px, 56vw, 248px);
           shape-outside: ellipse(100% 100% at 100% 0%); shape-margin: var(--space-4); }
  .sweep { float: right; display: block; width: 30%; height: clamp(148px, 40vw, 196px);
           shape-outside: ellipse(100% 100% at 100% 0%); shape-margin: var(--space-4); }
  .sweep .fill { fill: var(--surface-2); }
  .sweep .arc { fill: none; stroke: var(--border-2); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .text { padding: var(--space-5) var(--space-5) 0; }
  .text > * + * { margin-top: var(--space-2); }
  .eyebrow { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .title { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
           letter-spacing: -0.005em; word-spacing: var(--display-word-space); color: var(--ink-0);
           text-wrap: pretty; overflow-wrap: anywhere; }
  .badge { display: block; }
  /* The figures run inline, so they sit side by side wherever the curve leaves room, and drop below
     it where it does not. A figure is at most half the column wide, so a long caption wraps between its
     parts beside the curve instead of carrying its figure below the photo (the production read-back of
     2026-12-02: a swim with no CSS known, "Distance · time shows once your CSS is known", left a blank
     band under the title). */
  .figs :global(.fig) { display: inline-flex; vertical-align: top; max-width: 50%;
                        margin: var(--space-2) var(--space-5) 0 0; }
  .details { font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .text > .details { margin: var(--space-3) 0 0; }
  .pad { margin: 0; padding: 0 var(--space-5); }
</style>
