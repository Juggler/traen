<script>
  // The sessions coming up after today (`comingUp`, todayView.js), on a desktop's Today beside the week and
  // the body (DESIGN.md, "Desktop"); a phone has the week's strip and the Calendar for them, and shows the first
  // of them alone, under its day (`title`), once today's are done. Each is a list
  // row as Today's recent activities are (DESIGN.md, Rows): its sport's glyph, its title on one line, and a
  // line under it with its day, its time, its distance and "Key" when it is one, opening the session. Planned
  // says nothing (the date does, principle 3), so a row has no state.
  import SportGlyph from "./SportGlyph.svelte";
  import { openSession } from "../sessionNav.svelte.js";
  import { distanceLine } from "../sessionView.js";
  import { fmtDate } from "../dates.js";
  import { fmtDuration } from "../durations.js";
  import { displayTitle, rowTitle, SPORT_LABEL } from "../words.js";

  let { sessions, title = "Coming up" } = $props();

  const line = (s) => [fmtDate(s.date), fmtDuration(s.duration_min) || null, distanceLine(s),
    s.key ? "Key" : null, rowTitle(s).holds].filter(Boolean).join(" · ");
</script>

<section class="card" aria-labelledby="coming-h">
  <div class="head"><h2 class="h" id="coming-h">{title}</h2></div>
  <ul class="coming">
    {#each sessions as s (s.id)}
      <li>
        <!-- The whole title on hover, where the row cuts it (a mouse is what reads this card). -->
        <button type="button" class="crow" data-session={s.id} title={displayTitle(s.title)} onclick={() => openSession(s.id)}>
          <SportGlyph sport={s.sport} size={34} />
          <span class="main">
            <span class="cttl">{rowTitle(s).name}<span class="sr">, {SPORT_LABEL[s.sport] ?? SPORT_LABEL.other}</span></span>
            <span class="cmeta tnum">{line(s)}</span>
          </span>
          <svg class="go" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
        </button>
      </li>
    {/each}
  </ul>
</section>

<style>
  /* The recent activities' card and rows (RecentActivities, ActivityRow), so the two lists read alike. */
  .card { padding: var(--space-3) var(--space-5) var(--space-3); }
  .head { display: flex; align-items: center; min-height: 44px; }
  .h { margin: 0; font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .coming { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .coming > li + li { border-top: 1px solid var(--divider); }
  .crow { display: flex; align-items: center; gap: var(--space-3); width: 100%; min-height: 56px; padding: var(--space-2) 0;
          background: none; border: none; text-align: left; cursor: pointer; }
  .crow:hover .cttl { text-decoration: underline; }
  .crow:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-tag); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .cttl { font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cmeta { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .go { width: 18px; height: 18px; flex: 0 0 auto; fill: none; stroke: var(--ink-2); stroke-width: 2;
        stroke-linecap: round; stroke-linejoin: round; }
</style>
