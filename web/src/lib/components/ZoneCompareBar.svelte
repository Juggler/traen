<script>
  // Planned against done time in zone: one row per zone, paired bars in that zone's colour, the
  // planned one a light tint of it and the done one solid, with the minutes in figures beside them
  // (m003 TASK-011; the minutes, not the colours, carry the comparison). The key shows the two
  // weights in ink, since every row has its own colour. A row is a zone of one zone system, and
  // rows of two systems are labelled with theirs (zoneRows: a power and an HR "Z2").
  import { zoneRows, zoneTone } from "../zones.js";

  let { zones = [] } = $props();
  const rows = $derived(zoneRows(zones));
  const mixed = $derived(rows.some((z) => z.label !== z.zone));
  const max = $derived(Math.max(1, ...rows.flatMap((z) => [z.planned_min ?? 0, z.actual_min ?? 0])));
  const pct = (v) => `${(100 * (v ?? 0)) / max}%`;
  const mins = (v) => (v == null ? "none" : `${Math.round(v)}`);
  // Drawn, a side with no minutes is a dash: "none to 24" read as an error (the UI review of 2026-12-02).
  const shown = (v) => (v == null ? "–" : `${Math.round(v)}`);
  // ...and draws no bar: a sliver beside "–" claimed time that was not there (the design critic, 12-02).
  const none = (v) => !(Math.round(v ?? 0) > 0);
</script>

{#if rows.length}
  <figure class="zones">
    <figcaption class="head">
      <span class="cap">Time in zone, minutes</span>
      <span class="key" aria-hidden="true">
        <span class="item"><span class="sw planned"></span>Planned</span>
        <span class="item"><span class="sw done"></span>Done</span>
      </span>
    </figcaption>
    <ul class:mixed>
      {#each rows as z (z.key)}
        <li class="zrow" style:--zc={zoneTone(z.zone)} aria-label="{z.label}: {mins(z.planned_min)} planned, {mins(z.actual_min)} done">
          <span class="zlab tnum" aria-hidden="true">{z.label}</span>
          <span class="bars" aria-hidden="true">
            <span class="bar planned" class:none={none(z.planned_min)} style="width:{pct(z.planned_min)}"></span>
            <span class="bar done" class:none={none(z.actual_min)} style="width:{pct(z.actual_min)}"></span>
          </span>
          <span class="nums tnum" aria-hidden="true"><span class="p">{shown(z.planned_min)}</span><span class="to">→</span><span class="d">{shown(z.actual_min)}</span></span>
        </li>
      {/each}
    </ul>
  </figure>
{/if}

<style>
  .zones { margin: 0; display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: var(--space-2); }
  .key { display: inline-flex; gap: var(--space-3); font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .item { display: inline-flex; align-items: center; gap: var(--space-1); }
  .sw { width: 14px; height: 6px; border-radius: var(--r-bar); }
  .sw.planned { background: color-mix(in srgb, var(--ink-2) 30%, var(--surface)); }
  .sw.done { background: var(--ink-2); }
  ul { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: var(--space-2); }
  .zrow { display: grid; grid-template-columns: 36px minmax(0, 1fr) auto; align-items: center; column-gap: var(--space-3); }
  .mixed .zrow { grid-template-columns: 72px minmax(0, 1fr) auto; }
  .zlab { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-1); }
  .bars { display: flex; flex-direction: column; gap: 3px; }
  .bar { display: block; height: 6px; border-radius: var(--r-bar); min-width: 2px; }
  .bar.planned { background: color-mix(in srgb, var(--zc) 30%, var(--surface)); }
  .bar.done { background: var(--zc); }
  .bar.none { visibility: hidden; }
  /* Planned, an arrow, done: each number in a column of its own width, so the rows line up. */
  .nums { display: inline-grid; grid-template-columns: 3ch auto 3ch; column-gap: var(--space-1); align-items: baseline;
          font: 600 var(--fs-meta) var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); white-space: nowrap; }
  .p { text-align: right; font-weight: 500; color: var(--ink-2); }
  .d { text-align: right; }
  .to { font-weight: 500; color: var(--ink-2); }
</style>
