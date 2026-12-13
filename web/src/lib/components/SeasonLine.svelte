<script>
  // The season's line (`timeline`, planScreen.js): the months, the phases as bars (the current one in the
  // accent), today as a line down to its word, and each goal as a triangle, filled for an A race. Drawn on
  // the Plan's Season card and on a wide Today's (SeasonCard.svelte); a screen reader hears it as one
  // sentence (`timelineLabel`).
  import { timeline, timelineLabel } from "../planScreen.js";

  let { season, today } = $props();
  const line = $derived(timeline(season, today));
</script>

<div class="tl" role="img" aria-label={timelineLabel(season, today)}>
  <div class="months" aria-hidden="true">
    {#each line.ticks as t (t.key)}<span style:left="{t.left}%">{t.label}</span>{/each}
  </div>
  <div class="track" aria-hidden="true">
    {#each line.phases as p (p.id)}<span class="bar" class:cur={p.current} style:left="{p.left}%" style:width="{p.width}%"></span>{/each}
  </div>
  <div class="goals" aria-hidden="true">
    {#each line.goals as g (g.id)}
      <svg class="mark" class:a={g.priority === "A"} style:left="{g.left}%" viewBox="0 0 12 10"><path d="M6 1 11 9H1z" /></svg>
    {/each}
  </div>
  <!-- Today is a line from the phases down to its word, the word centred under it, so it never reads
       as the label of a goal's mark beside it (the design audit of 2026-12-03). -->
  <span class="todayline" aria-hidden="true" style:left="{line.today}%"></span>
  <div class="todayrow" aria-hidden="true">
    <span class="nowlabel" style:left="{line.today}%" class:start={line.today < 8} class:end={line.today > 92}>Today</span>
  </div>
</div>

<style>
  .tl { position: relative; margin: var(--space-2) 0 var(--space-3); }
  .months, .todayrow { position: relative; height: 18px; }
  .goals { position: relative; height: 14px; }
  .months span { position: absolute; top: 0; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .track { position: relative; height: 16px; margin: var(--space-1) 0; }
  .bar { position: absolute; top: 0; height: 16px; border-radius: var(--r-bar); background: var(--ink-3);
         box-shadow: inset 0 0 0 1px var(--surface); }
  .bar.cur { background: var(--accent); }
  /* From 6 px over the phases (months 18 + gap 4) to the top of its word (track 16, gap 4, goals 14). */
  .todayline { position: absolute; top: 16px; height: 42px; width: 2px; margin-left: -1px; background: var(--ink-0); border-radius: 1px; }
  .mark { position: absolute; top: 2px; width: 12px; height: 10px; margin-left: -6px; fill: none; stroke: var(--ink-0); stroke-width: 1.5; }
  .mark.a { fill: var(--ink-0); }
  .nowlabel { position: absolute; top: 2px; transform: translateX(-50%); font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-0); white-space: nowrap; }
  .nowlabel.start { transform: none; margin-left: -1px; }
  .nowlabel.end { transform: translateX(-100%); margin-left: 1px; }
</style>
