<script>
  // The Calendar on a wide screen (the desktop calendar's design, draft 2, D1 to D6, and the desktop's
  // mockup, DESIGN.md "Desktop"): four weeks as rows, Monday to Sunday as columns and each week's figures
  // in a column at the right, on one sheet under the screen's title and a light row of the columns' names.
  // Above it the month and year of the top row with its days and week numbers, and the steps that move
  // the four weeks by four, each saying where it goes ("Previous 4 weeks", "Next 4 weeks") and disabled
  // with its reason at the plan's ends as the phone's steps are, with "This week" first once this week is
  // not a row, so the two steps never move under the pointer. The rows are the focus week, the week
  // before it and the two after it: the focus is the address's week (`weekNav.start`), the one the
  // phone's Calendar shows, so the two keep one place.
  //
  // A day: its date ("1 Dec" on a month's first; today's with a filled "Today" mark, its cell in the
  // accent's area tint: nothing else orange), then its items in the phone's order:
  // sessions, activities no session claimed, standing commitments (GridTile, and a quiet two-line row
  // for a commitment still expected), then, as the phone's, where the plan of the day falls outside the
  // athlete's own week (`outsideLines`). An empty day draws nothing; a week with nothing planned says the
  // phone's line once across its days. A session's tile opens it in the side sheet (SideSheet, the
  // session page itself, `embedded`), which marks it selected and gives focus back to it when it closes;
  // an activity's opens the activity, as the phone's row does. Under the grid, once, the load chart's
  // note on CTL, ATL and TSB.
  //
  // `grid` is the `/api/plan/grid` payload with the live completions folded into its statuses
  // (CalendarGridPage); `loading` while the next window's read is on its way, the shown one kept.
  import { tick } from "svelte";
  import GridTile from "./GridTile.svelte";
  import GridWeek from "./GridWeek.svelte";
  import SessionPage from "./SessionPage.svelte";
  import SideSheet from "./SideSheet.svelte";
  import SportGlyph from "./SportGlyph.svelte";
  import { openActivity } from "../activityNav.svelte.js";
  import { showWeek } from "../weekNav.svelte.js";
  import { mondayForWeek, mondayOf } from "../dates.js";
  import {
    activityFigures, commitmentLine, gridDays, gridMondays, gridMonth, gridRange, gridSteps, holdsThisWeek,
    tileFigures, weekColumn,
  } from "../gridView.js";
  import { quietLine } from "../weekView.js";
  import { displayTitle, unbroken } from "../words.js";

  let { grid, refreshVersion = 0, loading = false } = $props();
  const uid = $props.id();

  const today = $derived(grid.today);
  const thisMonday = $derived(mondayOf(today));
  // The window as shown: the steps move from what the athlete sees, never from a read still on its way.
  const focus = $derived(mondayForWeek(grid.focus_week));
  const mondays = $derived(gridMondays(focus));
  const steps = $derived(gridSteps(focus, { available_weeks: grid.available_weeks, role_weeks: grid.role_weeks, today }));
  const rows = $derived((grid.weeks ?? []).map((week) => ({
    week, days: gridDays(week, today), column: weekColumn(week, today, grid.bands ?? []),
    ill: (week.ill ?? []).length > 0,
    quiet: !(week.sessions ?? []).length ? quietLine(week, today) : "",
  })));

  // A step that has nowhere to go stays focusable and says why (UX-017's disabled state), as the phone's.
  const earlierReason = "Your plan has no earlier weeks";
  const laterReason = "Your plan has no later weeks yet";
  let reason = $state(null);
  let heading = $state(null);
  function go(monday) {
    showWeek(monday === thisMonday ? null : monday);
  }
  function step(target, why) {
    if (target) {
      reason = null;
      go(target);
    } else {
      reason = why;
    }
  }
  async function backToThisWeek() {
    reason = null;
    showWeek(null);
    await tick();
    heading?.focus();
  }

  // The session open in the side sheet, and the tile that opened it, which takes the focus back.
  let open = $state(false);
  let openId = $state(null);
  let openTitle = $state("");
  let sheetRoot = $state(null);
  function openSessionSheet(session) {
    openId = session.id;
    openTitle = displayTitle(session.title);
    open = true;
  }
  async function closed() {
    const id = openId;
    openId = null;
    await tick();
    [...(sheetRoot?.querySelectorAll("[data-session]") ?? [])].find((el) => el.dataset.session === id)
      ?.focus({ preventScroll: true });
  }
</script>

{#snippet chevron(direction)}
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d={direction === "earlier" ? "M15 6l-6 6 6 6" : "M9 6l6 6-6 6"} /></svg>
{/snippet}

<div class="cgrid" bind:this={sheetRoot} aria-busy={loading ? "true" : undefined}>
  <header class="ghead">
    <div class="gtext" aria-live="polite">
      <h2 class="gmonth" tabindex="-1" bind:this={heading}>{gridMonth(mondays[0])}</h2>
      <p class="grange tnum">{gridRange(mondays)}</p>
    </div>
    <div class="gsteps">
      {#if !holdsThisWeek(focus, today)}
        <button type="button" class="gstep" data-step="this" onclick={backToThisWeek}>This week</button>
      {/if}
      <button type="button" class="gstep" aria-disabled={steps.earlier ? undefined : "true"}
              aria-describedby={steps.earlier ? undefined : `${uid}-earlier`} data-step="earlier"
              onclick={() => step(steps.earlier, earlierReason)}
              onfocus={() => (reason = steps.earlier ? null : earlierReason)} onblur={() => (reason = null)}>
        {@render chevron("earlier")}<span>Previous 4 weeks</span>
      </button>
      <button type="button" class="gstep" aria-disabled={steps.later ? undefined : "true"}
              aria-describedby={steps.later ? undefined : `${uid}-later`} data-step="later"
              onclick={() => step(steps.later, laterReason)}
              onfocus={() => (reason = steps.later ? null : laterReason)} onblur={() => (reason = null)}>
        <span>Next 4 weeks</span>{@render chevron("later")}
      </button>
    </div>
  </header>
  <!-- Each step that cannot go has its own reason, shown once it is focused or pressed. -->
  <p class="why" id="{uid}-earlier" hidden={reason !== earlierReason}>{earlierReason}</p>
  <p class="why" id="{uid}-later" hidden={reason !== laterReason}>{laterReason}</p>

  <section class="card gsheet" aria-label="Four weeks, {gridRange(mondays)}">
    <!-- The columns' names, held at the top while the weeks scroll under them; each day says its own
         name to a screen reader, so the row of names is drawn only. -->
    <div class="colhead" aria-hidden="true">
      <div class="dnames">{#each ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as name (name)}<span>{name}</span>{" "}{/each}</div>
      <span class="wname">Week</span>
    </div>
    {#each rows as row (row.week.iso_week)}
      {@const week = row.week}
      <section class="wrow" aria-labelledby="{uid}-{week.iso_week}" data-week={week.iso_week}>
        <!-- First for a screen reader, which hears the week's name and figures before its days; drawn at the right. -->
        <div class="wside"><GridWeek column={row.column} headingId="{uid}-{week.iso_week}" /></div>
        <div class="dayswrap" class:withquiet={!!row.quiet}>
          <ol class="days" aria-label="Days of {row.column.title}">
            {#each row.days as day (day.iso)}
              <li class="day" class:today={day.isToday} data-day={day.iso}>
                <span class="sr" id="{uid}-{day.iso}">{day.words}</span>
                <span class="dnum tnum" aria-hidden="true">{day.date}{#if day.isToday}<span class="tword">Today</span>{/if}</span>
                <!-- A week with days ill has a lane under its dates (the design's D8): a quiet band across
                     each run of days ill, "Ill" on its first; the day's words say it to a screen reader. -->
                {#if row.ill}
                  <span class="lane" class:on={day.ill} aria-hidden="true">{#if day.illFirst}Ill{/if}</span>
                {/if}
                {#if day.sessions.length || day.unplanned.length || day.commitments.length || day.outside.length}
                  <div class="items">
                    {#each day.sessions as s (s.id)}
                      {@const fig = tileFigures(s, week.session_loads?.[s.id])}
                      <GridTile sport={s.sport} title={displayTitle(s.title)} lines={fig.lines} mark={fig.state?.mark ?? null}
                                word={fig.state?.label ?? ""} done={fig.done} missed={fig.missed}
                                selected={open && openId === s.id} describedby="{uid}-{day.iso}" data-session={s.id}
                                onopen={() => openSessionSheet(s)} />
                    {/each}
                    {#each day.unplanned as u (u.activity_key ?? `${u.date}:${u.sport}:${u.duration_min}`)}
                      {@const fig = activityFigures(u)}
                      <GridTile sport={u.sport} title={fig.title} lines={fig.lines} mark="done" word={fig.word} quiet
                                describedby="{uid}-{day.iso}" data-activity={u.activity_key ?? undefined}
                                onopen={u.activity_key ? () => openActivity(u.activity_key) : null} />
                    {/each}
                    {#each day.commitments as c (`${c.date}:${c.commitment_id ?? c.label}`)}
                      <div class="commit">
                        <span class="cglyph" aria-hidden="true"><SportGlyph sport={c.sport} size={16} bare muted /></span>
                        <span class="ctext"><span class="ctitle">{c.label}</span><span class="sr">{", "}</span><span class="cline tnum">{commitmentLine(c)}</span></span>
                      </div>
                    {/each}
                    {#each day.outside as line (line)}<p class="outside tnum">{unbroken(line)}</p>{/each}
                  </div>
                {/if}
              </li>
            {/each}
          </ol>
          {#if row.quiet}<p class="quietline">{row.quiet}</p>{/if}
        </div>
      </section>
    {/each}
  </section>
  {#if grid.note}<p class="note">{grid.note}</p>{/if}
</div>

<!-- Keyed by session: nothing of the last one (its scroll, an open section, a draft) carries over. -->
<SideSheet bind:open label={openTitle} onclose={closed}>
  {#if openId}{#key openId}<SessionPage id={openId} {refreshVersion} embedded />{/key}{/if}
</SideSheet>

<style>
  /* The grid takes the window's whole width, as Stats does (the owner, 12-13: "use the full width"; it
     stopped at 1840 px before, D220's D1), so an ultrawide window gives its days the room. The week's
     column takes 17 % of the sheet, as the mockup's does, between 208 px, where the days need the room
     (a 1360 px window), and 300 px. */
  .cgrid { --week-col: clamp(208px, 17%, 300px); width: 100%; min-width: 0;
           display: flex; flex-direction: column; gap: var(--space-3); }

  /* The month and its range on one line, quiet under the screen's title; the steps at the right. */
  .ghead { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); min-width: 0; }
  .gtext { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--space-3); min-width: 0; }
  .gmonth { margin: 0; font: 700 var(--fs-lead)/1.3 var(--font-ui); color: var(--ink-0); white-space: nowrap; }
  .gmonth:focus { outline: none; }
  .grange { margin: 0; font: 500 var(--fs-small)/1.3 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .gsteps { flex: 0 0 auto; display: flex; align-items: center; gap: var(--space-2); }
  .gstep { height: 44px; display: inline-flex; align-items: center; gap: var(--space-1); padding: 0 var(--space-4);
           border: 1.5px solid var(--border-control); border-radius: var(--r-control); background: var(--surface);
           color: var(--ink-0); cursor: pointer; font: 600 var(--fs-small) var(--font-ui); white-space: nowrap; }
  .gstep[data-step="earlier"] { padding-left: var(--space-3); }
  .gstep[data-step="later"] { padding-right: var(--space-3); }
  .gstep:hover:not([aria-disabled="true"]) { background: var(--surface-2); }
  .gstep:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .gstep[aria-disabled="true"] { cursor: default; background: var(--surface-2); color: var(--ink-3); border-color: transparent; }
  .gstep svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round;
               stroke-linejoin: round; }
  .why { margin: calc(-1 * var(--space-2)) 0 0; text-align: right; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .why[hidden] { display: none; }

  /* One sheet. Its rows: the seven days, then the week's column, one template for the names above them. */
  /* Clipped to its corners (today's tint in a corner cell), without becoming a scroller, so the names
     above the days still hold at the top of the page's scroll. */
  .gsheet { padding: 0; overflow: clip; }
  .colhead, .wrow { display: grid; grid-template-columns: minmax(0, 1fr) var(--week-col); }
  /* The columns' names: a light row, each name over its own column's line. */
  .colhead { position: sticky; top: 0; z-index: 2; background: var(--surface);
             border-radius: var(--r-card) var(--r-card) 0 0; border-bottom: 1px solid var(--divider);
             font: 600 var(--fs-small)/1 var(--font-ui); color: var(--ink-1); }
  .dnames { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); }
  .dnames > span, .colhead .wname { padding: var(--space-3) var(--space-3); }
  .dnames > span + span { border-left: 1px solid var(--divider); }
  .colhead .wname { border-left: 1px solid var(--border-1); }
  .wrow + .wrow { border-top: 1px solid var(--divider); }
  .wside { grid-column: 2; grid-row: 1; display: flex; border-left: 1px solid var(--border-1); min-width: 0; }
  .wside > :global(*) { flex: 1; }
  .dayswrap { grid-column: 1; grid-row: 1; position: relative; min-width: 0; display: flex; }
  .days { list-style: none; margin: 0; padding: 0; flex: 1; display: grid; grid-template-columns: repeat(7, minmax(0, 1fr));
          min-width: 0; }
  .day { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; min-height: 132px;
         padding: var(--space-2) calc(var(--space-2) - 2px) var(--space-3); }
  .day + .day { border-left: 1px solid var(--divider); }
  /* A week with nothing planned says so once, across the foot of its days. */
  .withquiet .day { padding-bottom: calc(var(--space-6) + var(--space-2)); }
  .quietline { position: absolute; left: 0; right: 0; bottom: var(--space-3); margin: 0; text-align: center;
           font: 400 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); pointer-events: none; }
  /* Today: its cell in the accent's area tint, its date with a filled "Today" mark, white on the text
     accent as every small white label is (DESIGN.md, non-negotiable 2); nothing else orange. */
  .day.today { background: var(--accent-area); }
  .dnum { display: flex; align-items: center; gap: var(--space-1); min-height: 20px; padding: 0 2px;
          font: 600 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-1); }
  .today .dnum { color: var(--ink-0); font-weight: 700; }
  .tword { margin-left: auto; padding: 1px var(--space-2); border-radius: var(--r-tag); background: var(--accent-text);
           color: var(--on-accent); font: 700 var(--fs-caption)/1.4 var(--font-ui); }
  /* The illness lane: one line high in every day of the week, so the tiles stay level; a day ill is
     tinted to its cell's edges, so a run of days reads as one band, the day lines through it. */
  .lane { height: 20px; margin: 0 calc(-1 * (var(--space-2) - 2px)); padding: 0 calc(var(--space-2) - 2px);
          font: 600 var(--fs-caption)/20px var(--font-ui); color: var(--ink-1); white-space: nowrap; }
  .lane.on { background: var(--ill-band); }
  .items { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  /* An expected commitment: a quiet two-line row, not a control. */
  .commit { display: flex; align-items: flex-start; gap: var(--space-1); min-width: 0; padding: 2px 2px 0; }
  .cglyph { flex: 0 0 auto; display: inline-flex; padding-top: 1px; }
  .ctext { display: flex; flex-direction: column; min-width: 0; }
  .ctitle { font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .cline { font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .outside { margin: 0; padding: 0 2px; font: 600 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .note { margin: 0; font: 500 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-2); }
</style>
