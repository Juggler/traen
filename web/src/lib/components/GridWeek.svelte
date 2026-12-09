<script>
  // A row's week column in the Calendar's grid (the desktop calendar's D5): figures first, the same
  // lines in every row so they scan down the weeks (gridView.js's `weekColumn` says what each holds).
  // The week's name with its role, the phase at the right; the figures that lead, in the display face
  // with their units small beside them (Trained once the week has begun, else Planned, else the hours a
  // role aims for); Planned under Trained; the count; CTL in the load chart's blue, ATL in its red, and
  // TSB with its band's swatch and the band's words, never the swatch alone, then when they are of (a
  // drafted week's are the forecast's: grey, with no band); the plan's line of intent for the week last,
  // in the quiet ink. The heading names the row (`headingId`) for a screen reader.
  let { column, headingId } = $props();
</script>

<div class="wcol">
  <div class="wtop">
    <h3 class="wname" id={headingId}>{column.title}{#if column.role}<span class="wrole"><span class="dot" aria-hidden="true">{" · "}</span><span class="sr">{", "}</span>{column.role}</span>{/if}</h3>
    {#if column.phase}<span class="wphase">{column.phase}</span>{/if}
  </div>
  {#if column.lead}
    <p class="lead">
      <span class="lab">{column.lead.label}</span>
      <span class="figs tnum">
        {#if column.lead.time}<span class="fig"><span class="v">{column.lead.time.value}</span><span class="u">{column.lead.time.unit}</span></span>{/if}
        {#if column.lead.tss != null}<span class="fig">{#if column.lead.approx}<span class="ap">≈</span>{/if}<span class="v">{column.lead.tss}</span><span class="u">TSS</span></span>{/if}
      </span>
    </p>
  {/if}
  {#if column.aside}
    <p class="line"><span class="lab">{column.aside.label}</span> <span class="tnum">{column.aside.parts.join(" · ")}</span></p>
  {/if}
  {#if column.count || column.standing || column.ill}
    <!-- Each part whole: a line wraps between them, never inside one. -->
    <p class="line count">{#each [column.count, column.standing, column.ill].filter(Boolean) as part, i (part)}{#if i}{" · "}{/if}<span class="part">{part}</span>{/each}</p>
  {/if}
  {#if column.load}
    <div class="load" class:projected={column.load.projected}>
      <p class="lv tnum">
        <span class="lk">CTL</span> <span class="ctl">{column.load.ctl}</span>
        <span class="lk">ATL</span> <span class="atl">{column.load.atl}</span>
        <span class="lk">TSB</span> <span class="tsb">{column.load.tsb}</span>
      </p>
      <p class="lw">{#if column.load.words}<span class="sw" style:background={column.load.swatch} aria-hidden="true"></span>{column.load.words}{" · "}{/if}{column.load.when}</p>
    </div>
  {/if}
  {#if column.intent}<p class="intent">{column.intent}</p>{/if}
</div>

<style>
  .wcol { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; padding: var(--space-3) var(--space-4); }
  .wtop { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); min-width: 0; }
  .wname { margin: 0; min-width: 0; font: 600 var(--fs-small)/1.3 var(--font-ui); color: var(--ink-1); }
  .wrole { font-weight: 700; color: var(--ink-0); }
  .dot { color: var(--ink-3); font-weight: 500; }
  .wphase { flex: 0 1 auto; min-width: 0; text-align: right; font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  p { margin: 0; }
  /* The figures that lead: label small above, the figures in the display face, each unit small beside it. */
  .lead { display: flex; flex-direction: column; gap: 2px; }
  .lab { font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .figs { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--space-3); }
  .fig { display: inline-flex; align-items: baseline; gap: 3px; white-space: nowrap; }
  .v { font: var(--fw-figure) var(--fs-figure-sm)/1.05 var(--font-display); font-stretch: var(--display-stretch);
       font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .u { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .ap { font: 600 var(--fs-num)/1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-1); }
  .line { font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-1); }
  .line .lab { margin-right: 2px; }
  .count { color: var(--ink-1); }
  .part { white-space: nowrap; }
  /* CTL, ATL and TSB: the load chart's own colours on the two averages; TSB in ink, its band in words. */
  .load { display: flex; flex-direction: column; gap: 2px; padding-top: var(--space-2); border-top: 1px solid var(--divider); }
  .lv { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--space-1); font: 700 var(--fs-ui)/1.3 var(--font-ui);
        color: var(--ink-0); }
  .lk { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .lk:not(:first-child) { margin-left: var(--space-2); }
  .ctl { color: var(--load-ctl); }
  .atl { color: var(--load-atl); }
  /* A drafted week's values are the forecast's: grey, as the chart draws its projection, and no band. */
  .projected .ctl, .projected .atl, .projected .tsb { color: var(--ink-2); font-weight: 600; }
  .lw { display: flex; align-items: center; flex-wrap: wrap; gap: 0 var(--space-1); font: 500 var(--fs-caption)/1.35 var(--font-ui);
        color: var(--ink-2); }
  .sw { width: 10px; height: 10px; flex: 0 0 auto; border-radius: 2px; }
  .intent { margin-top: auto; padding-top: var(--space-1); font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2);
            overflow-wrap: anywhere; }
</style>
