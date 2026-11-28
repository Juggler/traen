<script>
  // Consistency calendar (GitHub-contributions style), plain HTML and CSS. The year is cut into 1 to 4
  // strips stacked one above the other, whichever count gives the largest square cell that fits the
  // card in BOTH directions (a wide card takes two, a narrow one more), so the calendar fills its card
  // and never runs under the title or the sentence. One ink ramp by daily load, mixed from the ink
  // token: not the accent, which marks the one highlight, today's cell, outlined. A tap or a hover on a
  // cell reads its day.
  import { heatmapLayout, monthRow } from "../../stats/layout.js";
  import { inkRamp } from "../../stats/scale.js";
  import { shortDate } from "../../dates.js";
  import { leave } from "../../stats/pointer.js";
  import Tip from "./Tip.svelte";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);

  const WEEKDAYS = ["Mon", "", "Wed", "", "Fri", "", ""];
  const ROWS = [0, 1, 2, 3, 4, 5, 6]; // weekday rows, rendered row-major

  function dowMon(iso) {
    const d = new Date(iso + "T00:00:00");
    return (d.getDay() + 6) % 7; // Mon=0 … Sun=6
  }

  // Pad to whole weeks (Mon→Sun), grouped one array per week column.
  const grid = $derived.by(() => {
    const cells = data?.cells ?? [];
    if (!cells.length) return { weeks: [], vmax: 0 };
    const vmax =
      data.vmax && data.vmax > 0 ? data.vmax : Math.max(1, ...cells.map((c) => c.value ?? 0));
    const padded = [];
    for (let i = 0, n = dowMon(cells[0].date); i < n; i++) padded.push(null);
    for (const c of cells) padded.push(c);
    while (padded.length % 7 !== 0) padded.push(null);
    const weeks = [];
    for (let i = 0; i < padded.length; i += 7) weeks.push(padded.slice(i, i + 7));
    return { weeks, vmax };
  });
  const byDate = $derived(new Map((data?.cells ?? []).map((c) => [c.date, c])));

  // The strip count whose cell is largest while the whole calendar fits the card. Its geometry
  // (3px gaps, 34px weekday column, 18px month row, 12px between strips, 24px legend row) is the
  // geometry of the styles below.
  const layout = $derived(heatmapLayout(grid.weeks.length, w, h));
  const strips = $derived.by(() => {
    if (!layout) return [];
    const out = [];
    for (let i = 0; i < grid.weeks.length; i += layout.cols) out.push(grid.weeks.slice(i, i + layout.cols));
    return out;
  });
  const months = (weeks) => monthRow(weeks.map((wk) => wk.find((c) => c)?.date ?? null));

  // The ink ramp (stats/scale.js), by the day's share of the scale's top.
  const ramp = inkRamp;
  function color(cell) {
    if (!cell || cell.value == null) return "var(--surface-2)";
    return ramp(Math.min(1, cell.value / (grid.vmax || 1)));
  }
  const lastDate = $derived((data?.cells ?? []).at(-1)?.date ?? null);

  function show(event) {
    const date = event.target?.dataset?.date;
    const cell = date ? byDate.get(date) : null;
    if (!cell) return;
    const box = event.currentTarget.closest(".wrap").getBoundingClientRect();
    tip = {
      x: event.clientX - box.left, y: event.clientY - box.top, title: shortDate(cell.date),
      rows: [cell.value == null ? ["Rest", ""] : ["Daily load", `${Math.round(cell.value)} TSS`]],
    };
  }
</script>

{#if grid.weeks.length}
  <div class="wrap" bind:clientWidth={w} bind:clientHeight={h}>
    {#if layout}
      <div class="stack" style="--cell:{layout.cell}px">
        <div class="legend" aria-hidden="true">
          <span>Daily load: less</span>
          {#each [0, 0.25, 0.5, 0.75, 1] as t}<i style:background={ramp(t)}></i>{/each}
          <span>more</span>
          <span class="tkey"><i class="todaykey"></i>Today</span>
        </div>
        {#each strips as weeks}
          <div class="heat" style="--weeks:{weeks.length}">
            <div class="months">{#each months(weeks) as m, i}<span class:last={i === weeks.length - 1}>{m}</span>{/each}</div>
            <div class="days">{#each WEEKDAYS as d}<span>{layout.cell >= 8 ? d : ""}</span>{/each}</div>
            <!-- svelte-ignore a11y_no_static_element_interactions -->
            <div class="cells" onpointerover={show} onpointerdown={show} onpointerleave={leave(() => (tip = null))}
                 onpointercancel={() => (tip = null)}>
              {#each ROWS as r}
                {#each weeks as wk}
                  <div class="cell" class:today={wk[r]?.date === lastDate} style:background={color(wk[r])} data-date={wk[r]?.date}></div>
                {/each}
              {/each}
            </div>
          </div>
        {/each}
      </div>
    {/if}
    <Tip bind:tip width={w} height={h} />
  </div>
{/if}

<style>
  .wrap { position: relative; height: 100%; overflow: hidden; display: flex; align-items: center; justify-content: center; }
  .stack { display: flex; flex-direction: column; gap: var(--space-3); }
  .heat {
    display: grid;
    grid-template-columns: 30px auto;   /* weekday labels | cells */
    grid-template-rows: 14px auto;      /* month labels | cells */
    column-gap: var(--space-1); row-gap: var(--space-1);
  }
  .months {
    grid-column: 2; grid-row: 1; display: grid; column-gap: 3px;
    grid-template-columns: repeat(var(--weeks), var(--cell));
    align-items: end; font: 500 var(--fs-caption)/1 var(--font-ui); color: var(--ink-2);
  }
  /* A month name runs over the next (unlabelled) columns rather than clip to "Oc";
     in a strip's last column it runs back over the previous one instead. */
  .months span { white-space: nowrap; overflow: visible; }
  .months span.last { justify-self: end; }
  .days {
    grid-column: 1; grid-row: 2; display: grid; row-gap: 3px;
    grid-template-rows: repeat(7, var(--cell));
    font: 500 var(--fs-caption)/1 var(--font-ui); color: var(--ink-2);
  }
  .days span { display: flex; align-items: center; }
  .cells {
    grid-column: 2; grid-row: 2; display: grid; gap: 3px;
    grid-template-columns: repeat(var(--weeks), var(--cell));
    grid-auto-rows: var(--cell);
  }
  .cell { border-radius: 2px; }
  /* Today: the calendar's one highlight. */
  .cell.today { outline: 2px solid var(--accent); outline-offset: 1px; }
  .legend { display: flex; flex-wrap: wrap; align-items: center; gap: 3px; margin-left: 34px; min-height: 12px;
            font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-1); }
  .legend i { display: inline-block; width: 12px; height: 12px; border-radius: 2px; }
  .tkey { display: inline-flex; align-items: center; gap: var(--space-1); margin-left: var(--space-3); }
  .legend i.todaykey { width: 10px; height: 10px; background: var(--surface-2); outline: 2px solid var(--accent); outline-offset: 1px; }
</style>
