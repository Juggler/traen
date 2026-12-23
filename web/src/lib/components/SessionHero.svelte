<script>
  // The opened session's card (m003 FEAT-002, UX-003, UX-004, TASK-011), drawn by the Session screen
  // (SessionDetail), which decides its words: its date line and small print (`eyebrow`, `details`:
  // parts that break only between themselves), its status under the title (`badge`), its key figures
  // (`figures`), a full-width row between the top and the profile (`lead`, the main set), and the
  // intensity profile at full size.
  //
  // The photo floats in the card's top-right corner, under half the card wide and of a fixed height, and
  // the text flows around its curve (`shape-outside` on the same ellipse the crop cuts, held a space-4
  // clear of it), so a long title runs on under the curve instead of down a narrow column (UI review
  // 2026-12-02: a six-line title in a column). The figures are one row below the curve and stay the
  // largest text on the card. Without a photo the card keeps
  // its silhouette: the corner becomes a quiet sweep with its contour lines, floated the same way, so
  // it never sits under text.
  //
  // The profile is left out when it has nothing to draw (strength, no steps) or would only repeat the
  // session's one step (a single step without a target, `repeatsTheStep`). It keeps each step's figure
  // under its mark and drops the names: the step list under the card names every step (the design
  // critics of 2026-12-02). The main set's figure is left off its mark when the `lead` row states it
  // (`stated`, the step's index), so the card says it once.
  import { displayTitle } from "../words.js";
  import { mainSegment, repeatsTheStep } from "../intensityProfile.js";
  import IntensityProfile from "./IntensityProfile.svelte";
  import Parts from "./Parts.svelte";
  import PhotoFrame from "./PhotoFrame.svelte";

  // `done`: a finished session, which wears the done surface Today's card wears and says Done over its
  // date line, so the session reads the same on both screens (the redesign of 2026-12-02); `badge` is for
  // the states a word must name (partial, modified, missed, a log filling in). `recorded`: the session's
  // recording is on the screen, so the card says what was done and leaves the planned profile to the plan;
  // its figures stand in columns, a row or two of three.
  let { session, photo = null, eyebrow = [], details = [], badge = null, figures, lead = null, stated = null,
        done = false, recorded = false } = $props();

  const profile = $derived(session?.preview ?? session?.structure);
  // The main effort's threshold, which the profile draws as its reference line once it resolves.
  const target = $derived(mainSegment(profile?.steps)?.target ?? null);
  // Only a drawing: a strength session or one without steps leaves the profile out rather than say why
  // (the card's main row counts a strength session's sets, and the structure says it has no steps; a
  // sentence about the profile explained the system, the design critic of 2026-12-02).
  const drawn = $derived(!recorded && (profile?.steps?.length ?? 0) > 0 && !repeatsTheStep(profile.steps));

  // The corner is as tall as the text beside it, between CORNER_MIN and its CSS height (the most): at a fixed
  // height a short title left a 110 px band under itself before the figures (the design audit of
  // 2026-12-03). A shorter corner only widens the lines beside it, so a second measure settles it. It is
  // fitted again when the card's width changes, once the fonts are in, and when its words change; never on
  // its own height, which the fit sets. Two figures or more start below the corner, so they are not beside it.
  const CORNER_MIN = 160;
  const CORNER_GAP = 12;
  function fitCorner(node) {
    let width = 0;
    const fit = () => {
      const corner = node.querySelector(".photo, .sweep");
      const text = node.querySelector(".text");
      if (!corner || !text) return;
      corner.style.height = "";
      const most = corner.getBoundingClientRect().height;
      if (!most) return; // not laid out (a hidden tab, a test without layout)
      const beside = [...text.children].filter((el) => !(el.classList.contains("figs") && el.querySelectorAll(".fig").length > 1));
      for (let pass = 0; pass < 2; pass += 1) {
        const last = beside.at(-1);
        if (!last) return;
        const need = last.getBoundingClientRect().bottom - node.getBoundingClientRect().top + CORNER_GAP;
        corner.style.height = `${Math.round(Math.min(most, Math.max(CORNER_MIN, need)))}px`;
      }
    };
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(([entry]) => {
      if (Math.round(entry.contentRect.width) === width) return;
      width = Math.round(entry.contentRect.width);
      fit();
    });
    watch?.observe(node);
    document.fonts?.ready.then(fit);
    return { update: fit, destroy: () => watch?.disconnect() };
  }
</script>

<article class="hero" class:done class:recorded aria-labelledby="hero-{session.id}">
  <div class="top" use:fitCorner={{ title: session.title, eyebrow, details, done, badge, photo }}>
    {#if photo}
      <div class="photo"><PhotoFrame {photo} eager contours={2} sizes="(max-width: 720px) 44vw, 280px" /></div>
    {:else}
      <svg class="sweep" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path class="fill" d="M100,0 H22 A78,78 0 0 0 100,78 Z" />
        {#each [12, 6, 0] as r (r)}<path class="arc" d="M{r},0 A{100 - r},{100 - r} 0 0 0 100,{100 - r}" />{/each}
      </svg>
    {/if}
    <div class="text">
      {#if done}<p class="state"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 8.4 7 10.8l4.5-5.6" /></svg>Done</p>{/if}
      <p class="eyebrow"><Parts parts={eyebrow} /></p>
      <h2 class="title" id="hero-{session.id}">{displayTitle(session.title)}</h2>
      {#if badge}<div class="badge">{@render badge()}</div>{/if}
      {#if details.length}<p class="details"><Parts parts={details} /></p>{/if}
      <div class="figs">{@render figures()}</div>
    </div>
  </div>

  {#if lead}<div class="pad">{@render lead()}</div>{/if}
  {#if drawn}
    <div class="pad">
      <IntensityProfile steps={profile.steps} sport={session.sport} named={false} {stated}
                        threshold={target && !target.is_relative ? target.threshold : null} />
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
     outside it. The height here is the most; `fitCorner` brings it down to the text beside it. */
  .photo { float: right; width: 44%; height: clamp(208px, 56vw, 248px);
           shape-outside: ellipse(100% 100% at 100% 0%); shape-margin: var(--space-4); }
  /* Fitted shorter, the photo keeps its top: the subject's head and its one orange item (a helmet, a cap)
     are high in every photo, and a centred crop cut the rider at the forehead (the critic of round 29). */
  .photo :global(img) { object-position: 50% 0%; }
  .sweep { float: right; display: block; width: 30%; height: clamp(148px, 40vw, 196px);
           shape-outside: ellipse(100% 100% at 100% 0%); shape-margin: var(--space-4); }
  .sweep .fill { fill: var(--surface-2); }
  .sweep .arc { fill: none; stroke: var(--border-2); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .text { padding: var(--space-5) var(--space-5) 0; }
  .text > * + * { margin-top: var(--space-2); }
  .eyebrow { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .hero.done { background: var(--done-surface); }
  /* Done, over the date line: the tick in the done colour, as Today's card draws it, and the word. */
  .state { margin: 0; display: flex; align-items: center; gap: var(--space-1); font: 700 var(--fs-meta)/1.4 var(--font-ui);
           color: var(--done-ink); }
  .text > .state + .eyebrow { margin-top: var(--space-1); }
  .state svg { width: 16px; height: 16px; flex: 0 0 auto; border-radius: 50%; background: var(--done); fill: none;
               stroke: var(--surface); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .title { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
           letter-spacing: -0.005em; word-spacing: var(--display-word-space); color: var(--ink-0);
           text-wrap: pretty; overflow-wrap: anywhere; }
  .badge { display: block; }
  /* Two figures or more are one row across the card, below the photo's curve: beside it the column is too
     narrow for two, and they stacked one above the other (the design critic of 2026-12-02). One figure
     stays beside the curve, at most half the row wide, so a long caption wraps between its parts there
     instead of leaving a blank band under the title ("Distance · time shows once your CSS is known", the
     production read-back of 2026-12-02). The small print (pool, difficulty) comes before them. */
  .figs:has(> :global(.fig + .fig)) { clear: right; }
  .figs :global(.fig) { display: inline-flex; vertical-align: top; max-width: 50%;
                        margin: var(--space-2) var(--space-5) 0 0; }
  .recorded .figs { display: grid; grid-template-columns: repeat(3, auto); justify-content: space-between;
                    column-gap: var(--space-3); padding-top: var(--space-3); }
  .recorded .figs :global(.fig) { max-width: none; margin: var(--space-2) 0 0; }
  .details { font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .details::first-letter { text-transform: uppercase; }
  .pad { margin: 0; padding: 0 var(--space-5); }
</style>
