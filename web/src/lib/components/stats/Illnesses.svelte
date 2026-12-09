<script>
  // Stats' Illness card (traen/pages/dashboard/illness.py, D220): how often and when the athlete was ill,
  // as recorded. One list, newest first: each year the server counts heads its illnesses, its count and
  // its days ill named once on its line (an illness counts in its first day's year, its days where they
  // fall), and each illness is a row: its days (the last one, or "ongoing"), what it was, and its days
  // ill. A row opens its first day's week on the Calendar (stats/window.js, D217), a link like every
  // row that goes somewhere, with its chevron. An illness whose date was not stated closes the list in
  // a group of its own and opens nothing. The words are "days ill", never time lost (E-S199). No
  // highlight and no colour: nothing here asks for attention. A long list scrolls inside the card.
  import { capitalised, count } from "../../words.js";
  import { shortDate, spanLabel } from "../../dates.js";

  let { data } = $props();
  const uid = $props.id();
  const groups = $derived(data.groups ?? []);

  /** A year's line: "2 illnesses · 11 days ill", a year only an earlier illness reached "3 days ill". */
  const totals = (g) => [g.illnesses ? count(g.illnesses, "illness", "illnesses") : null,
                         g.days ? `${count(g.days, "day")} ill` : null].filter(Boolean).join(" · ");
  /** A row's days: "8–11 Dec", "27 Sep – ongoing", "8 Dec – end not stated". */
  function when(row) {
    if (row.ongoing) return `${shortDate(row.first_day)} – ongoing`;
    if (!row.last_day) return `${shortDate(row.first_day)} – end not stated`;
    return spanLabel(row.first_day, row.last_day);
  }
</script>

{#snippet line(row, dated)}
  <span class="what">
    {#if dated}
      <span class="days tnum">{when(row)}</span>
      <span class="site">{capitalised(row.site)}</span>
    {:else}
      <span class="days">{capitalised(row.site)}</span>
      {#if row.ongoing}<span class="site">Ongoing</span>{/if}
    {/if}
  </span>
  {#if row.days != null}<span class="count tnum">{count(row.days, "day")}</span>{/if}
{/snippet}

<div class="list">
  {#each groups as g, i (g.year ?? "undated")}
    <section class="group" aria-labelledby="{uid}-y{i}">
      <h4 class="year" id="{uid}-y{i}">
        {#if g.year != null}
          <span class="tnum">{g.year}</span><span class="sum">{totals(g)}</span>
        {:else}
          <span>Date not stated</span>
        {/if}
      </h4>
      {#if g.rows.length}
        <ul>
          {#each g.rows as row (row.id)}
            <li>
              {#if row.href}
                <a class="row" href={row.href}>
                  {@render line(row, true)}
                  <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
                </a>
              {:else}
                <div class="row">{@render line(row, false)}</div>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  {/each}
</div>

<style>
  /* The plot's area is the card's to give; a list longer than it scrolls here, never the card. */
  .list { position: absolute; inset: 0; overflow-y: auto; overscroll-behavior: contain; }
  .group + .group { margin-top: var(--space-3); }
  /* A year's line: the year in ink, its totals in the second ink at the right, over a hairline. */
  .year { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); margin: 0;
          padding: 0 var(--space-1) var(--space-1) var(--space-3); border-bottom: 1px solid var(--divider);
          font: 700 var(--fs-small)/1.3 var(--font-ui); color: var(--ink-0); }
  .year .sum { font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); text-align: right; }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; border-bottom: 1px solid var(--divider); }
  li:last-child { border-bottom: none; }
  li > * { flex: 1; min-width: 0; }
  .row { display: flex; align-items: center; gap: var(--space-2); min-height: 44px; box-sizing: border-box;
         padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3); color: inherit; text-decoration: none; }
  a.row:hover { background: var(--surface-2); }
  a.row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-bar); }
  .what { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; }
  .days { font: 600 var(--fs-small)/1.25 var(--font-ui); color: var(--ink-0); white-space: nowrap; overflow: hidden;
          text-overflow: ellipsis; }
  .site { font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); white-space: nowrap; overflow: hidden;
          text-overflow: ellipsis; }
  .count { flex: none; font: 600 var(--fs-small)/1.2 var(--font-ui); color: var(--ink-0); text-align: right; }
  .chev { flex: none; width: 14px; height: 14px; fill: none; stroke: var(--ink-3); stroke-width: 2; stroke-linecap: round;
          stroke-linejoin: round; }
</style>
