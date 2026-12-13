<script module>
  import { rampShade } from "../../stats/scale.js";
  import { count } from "../../words.js";

  /**
   * The day kinds with a colour of their own (traen/pages/dashboard/consistency.py, D282), in the key's
   * order: each a swatch and its word there, and its word in the readout. A training day takes the
   * ramp's shade instead, and a day with no plan and nothing done (no kind), or today with its sessions
   * still to do, the empty well.
   */
  export const KINDS = {
    rest: { label: "Rest", tone: "var(--day-rest)" },
    missed: { label: "Missed", tone: "var(--missed)" },
    ill: { label: "Ill", tone: "var(--day-ill)" },
  };

  /** A day's fill: its kind's colour, a training day's shade by its share of `vmax`, or the empty well. */
  export function dayColor(cell, vmax) {
    if (cell?.kind in KINDS) return KINDS[cell.kind].tone;
    if (!cell || cell.value == null) return "var(--surface-2)";
    return rampShade(Math.min(1, cell.value / (vmax || 1)));
  }

  /**
   * The readout's rows for a day, `today` the calendar's last: its kind in words, its load where it
   * trained, and on a training day the sessions it left undone (missed, or today still planned).
   */
  export function dayRows(cell, today) {
    const load = cell.value == null ? [] : [["Daily load", `${Math.round(cell.value)} TSS`]];
    const sessions = count(cell.undone ?? 0, "session");
    switch (cell.kind) {
      case "ill": return [["Ill", ""], ...load];
      case "missed": return [["Missed", sessions]];
      case "planned": return [["Planned", sessions]];
      case "rest": return [["Rest day", ""]];
      default:
        if (!load.length) return [["Not planned", ""]];
        return cell.undone ? [...load, [cell.date < today ? "Missed" : "Planned", sessions]] : load;
    }
  }
</script>

<script>
  // Consistency calendar (GitHub-contributions style), plain HTML and CSS. The year is cut into 1 to 4
  // strips stacked one above the other, whichever count gives the largest square cell that fits the
  // card in BOTH directions (a wide card takes two, a narrow one more), so the calendar fills its card
  // and never runs under the title or the sentence. A training day takes one ramp by daily load,
  // mixed from the ramp token (--ramp); a planned rest day, a missed day and a day ill each take a colour of
  // their own (KINDS), named in the key and in the readout, never by colour alone. None is the accent,
  // which marks the one highlight, today's cell, outlined. A tap or a hover on a cell reads its day.
  import { heatmapLayout, monthRow } from "../../stats/layout.js";
  import { shortDate } from "../../dates.js";
  import { leave } from "../../stats/pointer.js";
  import Tip from "./Tip.svelte";

  let { data } = $props();
  let w = $state(0);
  let h = $state(0);
  let tip = $state(null);
  // The key's measured height: on a narrow card it wraps to a second line, and the cells shrink to make
  // room for it rather than run out of the card.
  let keyH = $state(0);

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
  // The kinds the year holds: only those are keyed.
  const keyed = $derived(Object.keys(KINDS).filter((kind) => (data?.cells ?? []).some((c) => c.kind === kind)));

  // The strip count whose cell is largest while the whole calendar fits the card. Its geometry
  // (3px gaps, 34px weekday column, 18px month row, 12px between strips, the key's height and the 12px
  // under it) is the geometry of the styles below.
  const layout = $derived(heatmapLayout(grid.weeks.length, w, h, { legendH: Math.max(keyH, 12) + 12 }));
  const strips = $derived.by(() => {
    if (!layout) return [];
    const out = [];
    for (let i = 0; i < grid.weeks.length; i += layout.cols) out.push(grid.weeks.slice(i, i + layout.cols));
    return out;
  });
  const months = (weeks) => monthRow(weeks.map((wk) => wk.find((c) => c)?.date ?? null));
  const lastDate = $derived((data?.cells ?? []).at(-1)?.date ?? null);

  function show(event) {
    const date = event.target?.dataset?.date;
    const cell = date ? byDate.get(date) : null;
    if (!cell) return;
    const box = event.currentTarget.closest(".wrap").getBoundingClientRect();
    tip = { x: event.clientX - box.left, y: event.clientY - box.top, title: shortDate(cell.date), rows: dayRows(cell, lastDate) };
  }
</script>

{#if grid.weeks.length}
  <div class="wrap" bind:clientWidth={w} bind:clientHeight={h}>
    {#if layout}
      <div class="stack" style="--cell:{layout.cell}px">
        <div class="legend" aria-hidden="true" bind:clientHeight={keyH}>
          <span class="ramp">Daily load: less{#each [0, 0.25, 0.5, 0.75, 1] as t}<i style:background={rampShade(t)}></i>{/each}more</span>
          {#each keyed as kind}<span class="key"><i style:background={KINDS[kind].tone}></i>{KINDS[kind].label}</span>{/each}
          <span class="key"><i class="todaykey"></i>Today</span>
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
                  <div class="cell" class:today={wk[r]?.date === lastDate} style:background={dayColor(wk[r], grid.vmax)} data-date={wk[r]?.date}></div>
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
  /* The key: the load's shades as one group, then a swatch and its word for each kind the year holds, then
     Today. No group breaks across a line; on a narrow card the groups wrap. */
  .legend { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-3); margin-left: 34px;
            min-height: 12px; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-1); }
  .ramp, .key { display: inline-flex; align-items: center; white-space: nowrap; }
  .ramp { gap: 3px; }
  .key { gap: var(--space-1); }
  .legend i { display: inline-block; width: 12px; height: 12px; border-radius: 2px; }
  .legend i.todaykey { width: 10px; height: 10px; background: var(--surface-2); outline: 2px solid var(--accent); outline-offset: 1px; }
</style>
