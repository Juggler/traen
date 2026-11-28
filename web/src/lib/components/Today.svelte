<script>
  import { tick } from "svelte";
  import { todayUsable } from "../todayTiming.js";
  import { contentRendered } from "../navigationTiming.js";
  // Today (m003 TASK-010; UX-007, FEAT-008, STORY-001; D161). The day, said once with "N of M done",
  // then its sessions, each one compact card of the same size (title; duration, sport, key; Done badge
  // or distance and shoe; its photo) that opens the session, where the target, profile and purpose
  // are; a finished one in the done surface. Then the day's check-ins, the week, the daily work, recent
  // activities and readiness, in one column at every width (UX-016).
  import Button from "./Button.svelte";
  import CompletionMeter from "./CompletionMeter.svelte";
  import FigureBlock from "./FigureBlock.svelte";
  import Inbox from "./Inbox.svelte";
  import PhotoFrame from "./PhotoFrame.svelte";
  import ReadinessPanel from "./ReadinessPanel.svelte";
  import RecentActivities from "./activity/RecentActivities.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import StatusBadge from "./StatusBadge.svelte";
  import { settleShoeWrites, shoeLine, shoeWrites } from "../shoes.svelte.js";
  import TrainingWeekStrip from "./TrainingWeekStrip.svelte";
  import { openSession } from "../sessionNav.svelte.js";
  import { interactions, toggleCompletion } from "../interactions.svelte.js";
  import { inbox } from "../inbox.svelte.js";
  import { photoFor } from "../photos.js";
  import { distanceLine } from "../sessionView.js";
  import { hoursAimed, quietDay, weekFigures } from "../weekView.js";
  import { asLine, displayTitle, SPORT_LABEL, WEEK_ROLE } from "../words.js";
  import { fmtDate, localToday } from "../dates.js";
  import { durationParts, fmtDuration } from "../durations.js";
  import { completionLocked, doneAsPlanned, isExecuted } from "../status.js";

  let { plan, readiness = null, fresh = true } = $props();

  $effect(() => {
    let live = true;
    tick().then(() => requestAnimationFrame(() => { if (live) todayUsable(); }));
    return () => { live = false; };
  });
  $effect(() => { contentRendered("today", fresh); });

  const weeks = $derived(plan?.weeks ?? []);
  // An athlete with no plan yet has no plan date: the viewer's own day stands in.
  const today = $derived(plan?.today ?? localToday());
  // The present ISO week, as the server names it, with or without sessions: never a later week.
  const week = $derived(weeks.find((w) => w.iso_week === plan?.current_week) ?? null);
  const weekHasSessions = $derived((week?.sessions ?? []).length > 0);
  const todaySessions = $derived((week?.sessions ?? []).filter((s) => s.date === today));

  // The day's training, each session its own card of the same size and order the plan gives them
  // (owner, 2026-11-22: no session outweighs another). Work of 15 minutes or less that is not key
  // (rehab, mobility) is a checklist under them, not a card.
  const micro = $derived(todaySessions.filter((s) => (s.duration_min ?? 0) <= 15 && !s.key));
  const daySessions = $derived(todaySessions.filter((s) => !micro.includes(s)));
  // Done as the week meter beside it counts done (status.js), so the day and the week agree.
  const doneCount = $derived(todaySessions.filter(doneAsPlanned).length);
  // A rest day points at the next session, so the screen still answers "what is next".
  const next = $derived(
    plan?.next_session ?? weeks.flatMap((w) => w.sessions ?? []).filter((s) => today && s.date > today)
      .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))[0] ?? null,
  );

  // A card's small print: its sport, its part and whether it is key; the day is said once above.
  const eyebrow = (s) => [SPORT_LABEL[s.sport] ?? "Session", s.part, s.key ? "Key session" : null]
    .filter(Boolean).join(" · ");
  // What a card says under its title before it is done: its target or distance, else its shoe.
  const subline = (s) => [distanceLine(s), s.shoe ? shoeLine(s.shoe, shoeWrites.sessions[s.id]) : null]
    .filter(Boolean).join(" · ");
  // A shoe line shows this tab's own choice until the payload carries it, then the payload's (shoes.svelte.js).
  $effect(() => {
    for (const s of [...todaySessions, next]) if (s?.shoe) settleShoeWrites("session", s.id, s.shoe);
  });
  // A finished session reads as finished at a glance: its card in the done surface. A partial or
  // modified one keeps the plain card, its badge says which.
  const finished = (s) => s.status === "completed";

  // The month keeps a frosty photo off a summer's day.
  const month = $derived(today ? Number(today.slice(5, 7)) : undefined);
  const photoOf = (s) => photoFor({ key: s.id, sport: s.sport, workoutType: s.workout_type ?? undefined, month });
  const photo = $derived(today ? photoFor({ key: today, rest: true, month }) : null);
  // The check-ins keep their live region mounted even with nothing in it (so an answer's result is
  // announced); on a quiet day their empty slot gives back the page's gap.
  const quiet = $derived(!(inbox.items ?? []).length && !inbox.error);


  // The week's planned time from the same minutes its bars draw, so the two always agree; done is the
  // same timed sessions once executed, so the two compare like with like. A session without minutes
  // is said beside the planned time rather than counted as nothing. The Week screen counts the week
  // with the same function (weekView.js), so both screens show the same times.
  const weekFig = $derived(weekFigures(week));
  const planned = $derived(weekFig.planned);
  const untimed = $derived(weekFig.untimed);
  const doneTime = $derived(weekFig.done);
  const nextTime = $derived(next ? durationParts(next.duration_min) : null);
  // A day with no session to lead with: a rest day, or a week whose sessions are not written.
  const dayLine = $derived(quietDay(week, { daily: micro.length > 0, next }));
  // The week's role from the plan, its intent as a line, and the hours it aims for where it has no
  // sessions yet to count.
  const role = $derived(week?.role ?? null);
  const aimed = $derived(!weekHasSessions ? hoursAimed(role) : null);
</script>

{#snippet checkIns()}
  <!-- The day's check-ins; each card names itself. -->
  <div class="checkins" class:quiet><Inbox /></div>
{/snippet}

{#snippet dayFrame(title, line, labelId, lineClass = "")}
  <!-- The session card's frame without a session in it: a rest day, or no plan yet. -->
  <div class="rest-top" class:nophoto={!photo}>
    <div class="rest-text">
      {#if today}<p class="eyebrow">{fmtDate(today)}</p>{/if}
      <h2 class="rest-title" id={labelId}>{title}</h2>
      <p class="rest-line {lineClass}">{line}</p>
    </div>
    {#if photo}<div class="rest-photo"><PhotoFrame {photo} eager sizes="(max-width: 720px) 40vw, 240px" /></div>{/if}
  </div>
{/snippet}



<div class="page">
  {#if !plan || weeks.length === 0}
    <!-- No plan yet: the server sends no plan when the athlete has neither a stored week nor a
         week's role, and else always the present week. The check-ins still show: Claude may ask
         before it writes the first plan. -->
    <section class="card rest-card" aria-labelledby="empty-h">
      {@render dayFrame("No plan yet", "No training weeks are planned yet.", "empty-h", "empty")}
    </section>
    {@render checkIns()}
  {:else}
    {#if daySessions.length}
      <!-- The day, said once, and how much of it is done; then its sessions, one card each. -->
      <div class="dayhead">
        <h2 class="daytitle" id="day-h">{fmtDate(today)}</h2>
        {#if todaySessions.length > 1}<span class="daycount tnum">{doneCount} of {todaySessions.length} done</span>{/if}
      </div>
      <ul class="days" aria-labelledby="day-h">
        {#each daySessions as s (s.id)}
          {@const executed = isExecuted(s.status) || s.status === "missed"}
          {@const time = durationParts(s.duration_min)}
          {@const sub = subline(s)}
          <li>
            <!-- One session: a compact card, the same for every session of the day, opening it. -->
            <button type="button" class="tile" class:done={finished(s)} data-session={s.id} onclick={() => openSession(s.id)}>
              <span class="ttext">
                <span class="ttitle">{displayTitle(s.title)}</span>
                <span class="tfoot">
                  {#if time}<span class="tdur tnum"><span class="tv">{time.value}</span><span class="tu">{time.unit}</span></span>{/if}
                  <span class="teye">{eyebrow(s)}</span>
                  {#if executed}
                    {#if s.status === "completed"}
                      <span class="donebadge"><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5 5 9l4.5-6" /></svg>Done</span>
                    {:else}<StatusBadge status={s.status} />{/if}
                  {:else if sub}<span class="tsub">{sub}</span>{/if}
                </span>
              </span>
              {#if photoOf(s)}<span class="tphoto"><PhotoFrame photo={photoOf(s)} crop="plain" sizes="240px" /></span>{/if}
            </button>
          </li>
        {/each}
      </ul>
    {:else}
      <!-- A rest day, designed: the day, what it holds, and the next session one tap away. In a week
           with no sessions it says so, and where the plan picks up. -->
      <section class="card rest-card" aria-labelledby="rest-h">
        {@render dayFrame(dayLine.title, dayLine.line, "rest-h")}
        {#if next}
          <div class="rest-next">
            <div class="next-line">
              <span class="next-label">Next</span>
              <span class="next-what">{displayTitle(next.title)}</span>
              <span class="next-when">
                {#if nextTime}<FigureBlock value={nextTime.value} unit={nextTime.unit} size="normal" />{/if}
                <span class="next-date">{fmtDate(next.date)}{#if distanceLine(next)} · {distanceLine(next)}{/if}</span>
                {#if next.shoe}<span class="next-date">{shoeLine(next.shoe, shoeWrites.sessions[next.id])}</span>{/if}
              </span>
            </div>
            <Button variant="primary" full onclick={() => openSession(next.id)}>Open next session</Button>
          </div>
        {/if}
      </section>
    {/if}


    {@render checkIns()}

    {#if week}
      <section class="card" aria-labelledby="week-h">
        <div class="weekhead">
          <div class="wname">
            <h2 class="wtitle" id="week-h">This week</h2>
            {#if role}<span class="tag role-tag"><span class="sr">{"Week role: "}</span>{WEEK_ROLE[role.role] ?? role.role}</span>{/if}
          </div>
          {#if weekHasSessions}<CompletionMeter {week} />{/if}
        </div>
        {#if role?.intent}
          <!-- The week's intent, the plan's words beside the week they are about. -->
          <div class="intent">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.5h16v10H9l-4 3.5v-3.5H4z" /></svg>
            <p>{asLine(role.intent)}</p>
          </div>
        {/if}
        {#if weekHasSessions || (week.unplanned ?? []).length}<TrainingWeekStrip {week} {today} />{/if}
        <div class="totals">
          {#if planned}<FigureBlock value={planned.value} unit={planned.unit}
                                    caption={untimed ? `Planned, plus ${untimed} untimed` : "Planned"} size="normal" />
          {:else if !weekHasSessions}<FigureBlock value="–" caption="No planned time" size="normal" />{/if}
          {#if doneTime}<FigureBlock value={doneTime.value} unit={doneTime.unit} caption="Done" size="normal" />{/if}
          <FigureBlock value={week.rollup?.session_count ?? 0} caption="Sessions" size="normal" />
          {#if week.rollup?.key_count}<FigureBlock value={week.rollup.key_count} caption="Key" size="normal" />{/if}
          {#if aimed}<FigureBlock value={aimed.value} unit={aimed.unit} caption="Hours aimed for" size="normal" />{/if}
        </div>
      </section>
    {/if}

    {#if micro.length}
      <section class="card">
        <SectionHeader title="Daily work" />
        <ul class="rows">
          {#each micro as s (s.id)}
            {@const done = isExecuted(s.status)}
            {@const tickError = interactions.writeErrors[`done:${s.id}`]}
            <li class="mrow">
              <button class="mcheck" class:on={done} role="checkbox" aria-checked={done}
                      aria-label="Mark {displayTitle(s.title)} completed" disabled={completionLocked(s)}
                      onclick={() => toggleCompletion(s.id, done)}>
                <span class="box" aria-hidden="true">{#if done}<svg viewBox="0 0 12 12"><path d="M2.5 6.5 5 9l4.5-6" /></svg>{/if}</span>
              </button>
              <button class="mtitle" class:done onclick={() => openSession(s.id)}>{displayTitle(s.title)}</button>
              {#if s.duration_min}<span class="mdur tnum">{fmtDuration(s.duration_min)}</span>{/if}
              <!-- A tick that did not land (interactions.writeErrors): it is taken back, and says so. -->
              {#if tickError}<p class="merror" role="alert">{tickError}</p>{/if}
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    <RecentActivities limit={6} />

    {#if readiness}<ReadinessPanel {readiness} />{/if}
  {/if}
</div>

<style>
  /* One column at every width (UX-016): the phone's layout, centred on a wider screen.
     width: 100% is load-bearing: .page is a flex item of the column-flex .content, and the
     auto cross-margins that centre it cancel align-items: stretch, so without it the page
     would size to its content, and a long unbroken title could push it past the viewport. */
  .page { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column;
          gap: var(--space-4); min-width: 0; overflow-x: clip; }
  .checkins { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .checkins.quiet { margin-top: calc(-1 * var(--space-4)); }
  .card { padding: var(--space-4) var(--space-5) var(--space-3); }

  /* The rest day and the empty state: the session card's frame, without a session in it. */
  .rest-card { border-radius: var(--r-hero); padding: 0 0 var(--space-5); overflow: hidden;
               display: flex; flex-direction: column; gap: var(--space-4); }
  .rest-top { display: grid; grid-template-columns: minmax(0, 1fr) 42%; min-height: 168px; }
  .rest-top.nophoto { grid-template-columns: minmax(0, 1fr); min-height: 0; }
  .rest-text { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-5) var(--space-3) 0 var(--space-5); min-width: 0; }
  .rest-photo { min-height: 168px; }
  .eyebrow { margin: 0; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .rest-title { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch);
                color: var(--ink-0); text-wrap: balance; }
  .rest-line, .empty { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }
  .rest-next { display: flex; flex-direction: column; gap: var(--space-3); padding: 0 var(--space-5); }
  .next-line { display: flex; flex-direction: column; gap: var(--space-1); padding-top: var(--space-3);
               border-top: 1px solid var(--divider); }
  .next-label { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .next-what { font: 700 var(--fs-lead)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .next-when { display: flex; align-items: baseline; flex-wrap: wrap; gap: var(--space-1) var(--space-3); }
  .next-date { font: 500 var(--fs-small) var(--font-ui); color: var(--ink-1); }

  /* The day's head on the page, then its sessions, one card each. */
  .dayhead { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3);
             padding: 0 var(--space-1); margin-bottom: calc(-1 * var(--space-2)); }
  .daytitle { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .daycount { font: 600 var(--fs-small) var(--font-ui); color: var(--ink-2); }
  .days { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-4); }
  /* A session: one compact card, the same for each, its photo curving out of the right edge. */
  .tile { position: relative; display: grid; grid-template-columns: minmax(0, 1fr) 124px; width: 100%; min-height: 72px;
          padding: 0; border: none; border-radius: var(--r-card); background: var(--surface); box-shadow: var(--shadow-card);
          text-align: left; cursor: pointer; overflow: hidden; }
  .tile.done { background: var(--done-surface); }
  .tile:hover .ttitle { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .ttext { display: flex; flex-direction: column; justify-content: center; gap: var(--space-1); min-width: 0;
           padding: var(--space-3) var(--space-3) var(--space-3) var(--space-4); }
  .teye { font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .ttitle { font: 700 var(--fs-num)/1.1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0);
            overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tfoot { display: flex; align-items: center; gap: var(--space-1) var(--space-2); min-width: 0; overflow: hidden; }
  .tdur { display: inline-flex; align-items: baseline; gap: 3px; }
  .tv { font: var(--fw-figure) var(--fs-num)/1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  .tu { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .tsub { min-width: 0; font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); overflow: hidden;
          text-overflow: ellipsis; white-space: nowrap; }
  .tphoto { position: relative; }
  /* A landscape photo (3:2) in a box of about the same shape, so the athlete stays whole; its left edge
     curves gently into the card, a quarter of the photo at most, never across the subject. */
  .tphoto > :global(.frame) { position: absolute; inset: 0; }
  .tphoto :global(picture) { clip-path: ellipse(100% 130% at 100% 50%); }
  .days { gap: var(--space-3); }
  .donebadge { display: inline-flex; align-items: center; gap: var(--space-1); padding: 2px var(--space-2) 2px 6px;
               border-radius: var(--r-chip); background: var(--done); color: var(--surface);
               font: 700 var(--fs-meta)/1.4 var(--font-ui); }
  .donebadge svg { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 2;
                   stroke-linecap: round; stroke-linejoin: round; }

  /* Rows: the daily work. */
  .rows { list-style: none; margin: var(--space-1) 0 0; padding: 0; display: flex; flex-direction: column; }
  .rows > li + li { border-top: 1px solid var(--divider); }
  .tag { flex: 0 0 auto; display: inline-flex; align-items: center; gap: var(--space-1); padding: 2px var(--space-2);
         border-radius: var(--r-chip); background: var(--surface-2); font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-1); }

  .mrow { display: flex; flex-wrap: wrap; align-items: center; gap: 0 var(--space-2); min-height: 52px; }
  .merror { flex-basis: 100%; margin: 0 0 var(--space-2); font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  /* A 44 px target around a 22 px box. */
  .mcheck { width: 44px; height: 44px; flex: 0 0 auto; margin-left: calc(-1 * var(--space-3)); padding: 0; border: none;
            background: none; cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
            border-radius: var(--r-input); }
  .box { width: 22px; height: 22px; border: 1.5px solid var(--border-control); border-radius: var(--r-tag);
         background: var(--surface); display: inline-flex; align-items: center; justify-content: center; color: var(--surface); }
  .box svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .mcheck.on .box { background: var(--done); border-color: var(--done); }
  .mcheck:disabled { cursor: default; }
  .mcheck:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .mtitle { flex: 1; min-width: 0; min-height: 44px; text-align: left; background: none; border: none; padding: 0; cursor: pointer;
            font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .mtitle.done { color: var(--ink-2); text-decoration: line-through; text-decoration-thickness: 1px; }
  .mtitle:hover { text-decoration: underline; }
  .mtitle:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-bar); }
  .mdur { flex: 0 0 auto; font: 500 var(--fs-small) var(--font-ui); color: var(--ink-2); }

  /* The week: its strip, then three figures. */
  .weekhead { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3);
              min-height: 44px; margin-bottom: var(--space-2); }
  .wname { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); min-width: 0; }
  .wtitle { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .role-tag { color: var(--ink-0); }
  /* The week's intent: a note plate inside the card, in the panel surface. */
  .intent { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: var(--space-3); margin: 0 0 var(--space-2);
            padding: var(--space-3); border-radius: var(--r-inner); background: var(--surface-2); }
  .intent svg { width: 20px; height: 20px; fill: none; stroke: var(--ink-2); stroke-width: 1.6; stroke-linejoin: round; }
  .intent p { margin: 0; font: 400 var(--fs-body)/1.4 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .totals { display: grid; grid-template-columns: repeat(auto-fit, minmax(72px, 1fr)); gap: var(--space-3);
            margin: var(--space-3) 0 0; padding: var(--space-3) 0 var(--space-1); border-top: 1px solid var(--divider); }

</style>
