<script>
  // Week, the Calendar tab (m003 TASK-012; UX-009, UX-004, FEAT-006, FEAT-008). One week
  // at a time, so all seven days fit a phone's screen: the week and its dates with the
  // steps to the weeks around it; then the week itself, one card: its figures (planned against
  // done, sessions completed), its time by sport, its seven-day profile (Today's week strip, drawn
  // from the same minutes) and a slim photo of its key session in the card's corner; then the
  // days, then the week's role from the plan (its intent, the hours aimed for, its phase), or, on a
  // week, the note its row stores. A row opens its session: beside the week where
  // there is room for both, on its own otherwise. Everything the old agenda showed is
  // here: every week of the plan (a step at a time, with "This week" back), the rows' links,
  // unplanned activities, standing commitments, the done and missed states, and the split view.
  //
  // UX-009's fit (seven days of a nine-session week on a 375 x 812 phone, with room to spare) holds
  // on any weekday because nothing above the days grows with the week's progress or its words: the
  // dates stay on one line, the time by sport stays on one line (sport glyphs where the
  // card is narrow), the strip's legend stays on one line, and every row is two lines. Only "Not in
  // the count" comes and goes, one line, and the budget keeps room for it.
  import { tick } from "svelte";
  import { MediaQuery } from "svelte/reactivity";
  import Button from "./Button.svelte";
  import FigureBlock from "./FigureBlock.svelte";
  import SportGlyph from "./SportGlyph.svelte";
  import PhotoFrame from "./PhotoFrame.svelte";
  import SessionPage from "./SessionPage.svelte";
  import TrainingWeekStrip from "./TrainingWeekStrip.svelte";
  import WeekAgenda from "./WeekAgenda.svelte";
  import { openSession } from "../sessionNav.svelte.js";
  import { showWeek, weekNav } from "../weekNav.svelte.js";
  import { localToday, mondayOf, weekDates } from "../dates.js";
  import { photoFor } from "../photos.js";
  import { countAside, defaultSession, keySession, nextPlannedWeek, quietLine, roleLine, weekFigures, weekList, weekTitle } from "../weekView.js";
  import { WEEK_ROLE } from "../words.js";

  let { plan, refreshVersion = 0 } = $props();

  // A session opens beside the week only where both have room: the side navigation (232 px), the
  // page's padding, the week's 360 px and a session panel of at least 390 px. Below that (a tablet
  // at 768 px included) the week is one centred column and a row opens its session on its own.
  const split = new MediaQuery("(min-width: 1100px)");

  const today = $derived(plan?.today ?? localToday());
  const thisMonday = $derived(mondayOf(today));
  const weeks = $derived(weekList(plan?.weeks ?? [], today));
  const index = $derived.by(() => {
    const want = weekNav.start ? mondayOf(weekNav.start) : thisMonday;
    const at = weeks.findIndex((w) => w.start_date === want);
    return at >= 0 ? at : weeks.findIndex((w) => w.start_date === thisMonday);
  });
  const week = $derived(weeks[index] ?? null);
  const prev = $derived(weeks[index - 1] ?? null);
  const next = $derived(weeks[index + 1] ?? null);
  const isThisWeek = $derived(week?.start_date === thisMonday);
  const figures = $derived(week ? weekFigures(week) : null);
  const hasRows = $derived(!!week && [week.sessions, week.unplanned, week.commitments].some((rows) => rows?.length));
  const onward = $derived(week && !hasRows ? nextPlannedWeek(weeks, week) : null);
  const title = $derived(week ? weekTitle(week, today) : "");
  // The sports the time-by-sport line can draw as a glyph where the card is narrow; any other keeps
  // its word.
  const GLYPHED = new Set(["swim", "bike", "run", "strength"]);
  // The week's photo, slim (UX-005: at most 12% of the first viewport): its key session's sport and
  // type, else its longest session's, in the month the week starts.
  const photo = $derived.by(() => {
    const lead = keySession(week);
    if (!lead) return null;
    return photoFor({ key: lead.id, sport: lead.sport, workoutType: lead.workout_type,
                      month: Number(week.start_date.slice(5, 7)) });
  });
  // An empty week points on to the next week that has sessions.
  const onwardLabel = $derived(
    !onward ? "" : weekTitle(onward, today) === "Next week" ? "Go to next week" : `Go to ${weekDates(onward)}`,
  );

  function go(target) {
    if (target) showWeek(target.start_date === thisMonday ? null : target.start_date);
  }

  // "This week" goes once it is shown, so focus moves to the week's heading rather than the page.
  let heading = $state(null);
  async function backToThisWeek() {
    reason = null;
    showWeek(null);
    await tick();
    heading?.focus();
  }
  async function goAndFocus(target) {
    go(target);
    await tick();
    heading?.focus();
  }

  // A step that has nowhere to go stays focusable and says why (UX-017's disabled state).
  const uid = $props.id();
  let reason = $state(null);
  const prevReason = "Your plan has no earlier weeks";
  const nextReason = "Your plan has no later weeks yet";
  function step(target, why) {
    if (target) {
      reason = null;
      go(target);
    } else {
      reason = why;
    }
  }

  // The desktop panel: the athlete's pick when it is in the shown week, else today's session or the
  // week's first.
  let selectedId = $state(null);
  const selected = $derived(
    (selectedId ? week?.sessions?.find((s) => s.id === selectedId) : null) ?? defaultSession(week, today),
  );
  const besideWeek = $derived(split.current && !!selected);

  let panel = $state();
  // The panel scrolls inside the page's scroll area, which is shorter than the window by the top bar
  // and its own padding: measured, so the panel's end is never out of reach.
  let panelMax = $state(null);
  $effect(() => {
    if (!panel) return;
    const area = panel.closest("main.content");
    if (!area) return;
    const fit = () => {
      const pad = parseFloat(getComputedStyle(area).paddingTop) + parseFloat(getComputedStyle(area).paddingBottom);
      panelMax = `${area.clientHeight - pad}px`;
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  });
  $effect(() => {
    void selected?.id;
    panel?.scrollTo?.(0, 0);
  });

  function open(id) {
    if (split.current) selectedId = id;
    else openSession(id);
  }
</script>

{#snippet arrow(direction)}
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d={direction === "prev" ? "M15 6l-6 6 6 6" : "M9 6l6 6-6 6"} /></svg>
{/snippet}

{#if !plan || !(plan.weeks ?? []).length || !week}
  <section class="card empty-card" aria-labelledby="week-empty-h">
    <h2 class="etitle" id="week-empty-h">No plan yet</h2>
    <p class="empty">No training weeks are planned yet.</p>
  </section>
{:else}
  <div class="cal" class:split={besideWeek}>
    <div class="week">
      <header class="head">
        <div class="htext" aria-live="polite">
          <h2 class="wtitle" tabindex="-1" bind:this={heading}>{title}</h2>
          <p class="wdates tnum">{weekDates(week)}</p>
        </div>
        <div class="steps">
          {#if !isThisWeek}
            <Button variant="quiet" onclick={backToThisWeek}>This week</Button>
          {/if}
          <button type="button" class="step" aria-disabled={prev ? undefined : "true"}
                  aria-label={prev ? `Previous week, ${weekDates(prev)}` : "Previous week"}
                  aria-describedby={prev ? undefined : `${uid}-prev`} onclick={() => step(prev, prevReason)}
                  onfocus={() => (reason = prev ? null : prevReason)}
                  onblur={() => (reason = null)}>{@render arrow("prev")}</button>
          <button type="button" class="step" aria-disabled={next ? undefined : "true"}
                  aria-label={next ? `Next week, ${weekDates(next)}` : "Next week"}
                  aria-describedby={next ? undefined : `${uid}-next`} onclick={() => step(next, nextReason)}
                  onfocus={() => (reason = next ? null : nextReason)}
                  onblur={() => (reason = null)}>{@render arrow("next")}</button>
        </div>
      </header>
      <!-- Each step that cannot go has its own reason, shown once it is focused or pressed. -->
      <p class="why" id="{uid}-prev" hidden={reason !== prevReason}>{prevReason}</p>
      <p class="why" id="{uid}-next" hidden={reason !== nextReason}>{nextReason}</p>

      {#if hasRows}
        <section class="card sum" aria-label="{title} in figures">
          <!-- Beside an open session the panel carries the photo, so the week's card goes without. -->
          {#if photo && !besideWeek}<div class="ph"><PhotoFrame {photo} crop="sweep" sizes="160px" /></div>{/if}
          <div class="figs" class:withphoto={!!photo && !besideWeek}>
            {#if figures.planned}
              <FigureBlock value={figures.planned.value} unit={figures.planned.unit} size="normal"
                           caption={figures.untimed ? `Planned, plus ${figures.untimed} untimed` : "Planned"} />
            {:else}
              <FigureBlock value="–" size="normal" caption="No planned time" />
            {/if}
            {#if figures.done}<FigureBlock value={figures.done.value} unit={figures.done.unit} size="normal" caption="Done" />{/if}
            <!-- The count: sessions done as planned ("Done" on their rows). -->
            <FigureBlock value={String(figures.completed)} unit="of {figures.sessions}" size="normal" caption="Sessions done" />
          </div>
          <!-- What the count leaves out, in the rows' words, on a line of its own under the figures. -->
          {#if countAside(figures)}<p class="aside">Not in the count: {countAside(figures)}</p>{/if}
          {#if figures.bySport.length}
            <!-- Planned time: said in words once anything is done, so a plan figure never reads as a result.
                 One line: where the card is narrow a sport is its glyph, its word read out. -->
            <p class="split">{#if figures.done}<span class="spk">Planned:</span>{:else}<span class="sr">Planned time by sport: </span>{/if}{#each figures.bySport as sp (sp.sport)}<span class="sp" class:glyphed={GLYPHED.has(sp.sport)}><span class="spg" aria-hidden="true"><SportGlyph sport={sp.sport} size={14} bare /></span><span class="spl">{sp.label} </span>{#if sp.time}<span class="tnum">{sp.time}</span>{/if}</span>{/each}</p>
          {/if}
          <TrainingWeekStrip {week} {today} compact label="{title}, time by day" />
        </section>
      {/if}

      <section class="card days" aria-label="{title}, day by day">
        <WeekAgenda {week} {today} unplanned={!hasRows} selectedId={besideWeek ? selected?.id : null} onopen={open} />
      </section>
      {#if !hasRows}
        <section class="card quiet-card">
          <p class="quiet-line">{quietLine(week, today)}</p>
          {#if onward}
            <Button variant="secondary" onclick={() => goAndFocus(onward)}>{onwardLabel}</Button>
          {/if}
        </section>
      {/if}

      {#if week.role}
        <!-- The week's role from the plan, where the old week note sat: the role, its intent, and the
             hours aimed for and the phase it sits in. A role is said, never judged against the week. A
             note the week's row still stores shows under it. -->
        <section class="card rolecard" aria-labelledby="{uid}-role">
          <div class="roleline">
            <h3 class="roleh" id="{uid}-role">{WEEK_ROLE[week.role.role] ?? week.role.role}</h3>
            <span class="rolesub">Week role</span>
          </div>
          <p class="roleintent">{week.role.intent}</p>
          {#if roleLine(week.role)}<p class="rolemeta">{roleLine(week.role)}</p>{/if}
        </section>
      {/if}
      {#if week.notes}
        <section class="card note" aria-label="Week note">
          <svg class="noteicon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.5h16v10H9l-4 3.5v-3.5H4z" /></svg>
          <p class="notetext"><span class="noteh">Week note</span>{week.notes}</p>
        </section>
      {/if}
    </div>

    {#if besideWeek}
      <!-- Keyed by session, and scrolled to its top on each pick: nothing of the last session
           (its scroll, its open "Why this session?", a draft) carries over to the next. -->
      <aside class="panel" bind:this={panel} style:--panel-max={panelMax}>{#key selected.id}<SessionPage id={selected.id} {refreshVersion} embedded />{/key}</aside>
    {/if}
  </div>
{/if}

<style>
  /* One column at every width (UX-016), the phone's layout centred; where a session opens beside it,
     the week keeps a phone's width on the left. */
  .cal { width: 100%; max-width: 640px; margin: 0 auto; min-width: 0; }
  .cal.split { max-width: 1340px; display: grid; grid-template-columns: 360px minmax(390px, 1fr); gap: var(--space-5);
               align-items: start; }
  .week { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  /* On the narrowest phones the cards sit closer, so a nine-session week keeps its seven days
     above the navigation (UX-009). */
  @media (max-width: 400px) { .week { gap: var(--space-1); } }
  .panel { min-width: 0; position: sticky; top: 0; max-height: var(--panel-max, 100vh); overflow: auto; }

  /* The thing at hand: the week, its dates and the steps to the weeks around it. */
  .head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-2); min-width: 0; }
  .htext { min-width: 0; display: flex; flex-direction: column; }
  .wtitle { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
            color: var(--ink-0); }
  .wtitle:focus { outline: none; }
  .wdates { margin: 0; font: 500 var(--fs-small)/1.2 var(--font-ui); color: var(--ink-1); white-space: nowrap; }
  .steps { flex: 0 0 auto; display: flex; align-items: center; gap: var(--space-1); }
  .step { width: 44px; height: 44px; display: inline-flex; align-items: center; justify-content: center; padding: 0;
          border: 1.5px solid var(--border-control); border-radius: var(--r-control); background: var(--surface);
          color: var(--ink-0); cursor: pointer; }
  .step:hover:not([aria-disabled="true"]) { background: var(--surface-2); }
  .step:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .step[aria-disabled="true"] { cursor: default; background: var(--surface-2); color: var(--ink-3); border-color: transparent; }
  .step svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round;
              stroke-linejoin: round; }
  .why { margin: calc(-1 * var(--space-1)) 0 0; text-align: right; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .why[hidden] { display: none; }

  /* The week itself: its figures, its time by sport and its seven-day profile, one card, with a
     slim photo curving out of its top-right corner beside the figures, never under them. */
  .sum { position: relative; overflow: hidden; display: flex; flex-direction: column; gap: var(--space-1);
         padding: var(--space-2) var(--space-4); container-type: inline-size; }
  /* The photo ends above the first line under the figures, so that line has the card's width. */
  .ph { position: absolute; top: 0; right: 0; width: 31%; height: 52px; }
  .figs { display: flex; gap: var(--space-3); min-width: 0; }
  .figs.withphoto { padding-right: calc(31% - var(--space-2)); }
  /* A figure keeps its unit beside it; a long caption wraps under it instead. */
  .figs > :global(*) { flex: 0 1 auto; }
  .figs :global(.num) { flex-wrap: nowrap; }
  /* The lines under the figures sit closer than the card's blocks: their own leading spaces them. */
  .split { margin: calc(var(--space-1) / -2) 0 0; display: flex; flex-wrap: wrap; gap: 0 var(--space-2);
           font: 600 var(--fs-caption)/1.35 var(--font-ui); color: var(--ink-1); }
  .sp { display: inline-flex; align-items: center; gap: var(--space-1); white-space: nowrap; }
  .spl { font-weight: 500; color: var(--ink-2); }
  .spg { display: none; }
  /* Four sports in words need a card of about 390 px, a phone's card is 343 to 398: there a sport is
     its glyph, as on its rows, and its word stays for a screen reader. */
  @container (max-width: 399px) {
    .glyphed .spg { display: inline-flex; }
    .glyphed .spl { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip: rect(0 0 0 0);
                    white-space: nowrap; border: 0; padding: 0; }
  }
  .spk { font-weight: 600; color: var(--ink-2); }
  .aside { margin: calc(var(--space-1) / -2) 0 0; font: 500 var(--fs-caption)/1.35 var(--font-ui); color: var(--ink-2); }

  /* The days. */
  .days { padding: 2px var(--space-1); }

  .quiet-card { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3);
                padding: var(--space-5); }
  .quiet-line { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }

  /* The week's note: the plan author's word on the week, under the days it explains. */
  .note { display: flex; gap: var(--space-3); padding: var(--space-3) var(--space-4); }
  .noteicon { width: 22px; height: 22px; flex: 0 0 auto; margin-top: 1px; fill: none; stroke: var(--ink-2);
              stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
  .noteh { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .noteh::after { content: "·"; margin: 0 var(--space-2); color: var(--ink-3); }
  .notetext { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); white-space: pre-line;
              overflow-wrap: anywhere; }

  /* The week's role: a word, the plan's line of intent, then what it aims for and where it sits. */
  .rolecard { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4); }
  .roleline { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); min-width: 0; }
  .roleh { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .rolesub { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .roleintent { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); white-space: pre-line;
                overflow-wrap: anywhere; }
  .rolemeta { margin: 0; font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); }

  .empty-card { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-3);
                padding: var(--space-5); }
  .etitle { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
            color: var(--ink-0); }
  .empty { margin: 0 0 var(--space-2); font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
