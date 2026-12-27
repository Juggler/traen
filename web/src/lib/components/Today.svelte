<script>
  import { tick } from "svelte";
  import { todayUsable } from "../todayTiming.js";
  import { contentRendered } from "../navigationTiming.js";
  // Today (m003 TASK-010; UX-007, FEAT-008, STORY-001; D161). The day, said once with "N of M done"
  // and the time still to do, then its sessions, each one compact card of the same size (title on up to
  // two lines; duration, sport, distance and key; a Done badge or the shoe; its photo) that opens the
  // session, where the target, profile and purpose are; a finished one in the done surface. Then the
  // day's check-ins, the week, the daily work, recent activities and readiness, in one column on a phone
  // and up to 1280 px (UX-016). The UI review of 2026-12-02 (WORKLOG D209) set this layout. A desktop
  // spreads the same cards into columns (DESIGN.md, "Desktop"; the layout at the foot of the markup).
  import { MediaQuery } from "svelte/reactivity";
  import Button from "./Button.svelte";
  import ComingUp from "./ComingUp.svelte";
  import EffortAsk from "./EffortAsk.svelte";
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
  import { interactions, toggleCompletion, underWay } from "../interactions.svelte.js";
  import { photoFor } from "../photos.js";
  import { distanceLine } from "../sessionView.js";
  import { hoursAimed, quietDay, weekFigures } from "../weekView.js";
  import { asLine, displayTitle, SPORT_LABEL, WEEK_ROLE } from "../words.js";
  import { fmtDate, localToday } from "../dates.js";
  import { durationParts, fmtDuration } from "../durations.js";
  import { completionLocked, doneAsPlanned, isExecuted, weekCompletion } from "../status.js";
  import { comingUp, todayLayout } from "../todayView.js";
  import { isCard } from "../stats/card.js";
  import { TODAY_QUERIES, todayColumns } from "../desk.js";

  // `snap`: App's Stats read, asked for while a window is wide enough for Stats' cards here (`snapFailed`:
  // it failed, with nothing to show); `hasPlan`: the plan has items, so it may have a season; `refreshVersion`:
  // App's refresh signal, which the season's own read follows.
  let { plan, readiness = null, fresh = true, snap = null, snapFailed = false, hasPlan = false,
        refreshVersion = 0 } = $props();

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
  // Done as the week meter beside it counts done (status.js), so the day and the week agree; what is
  // left is the planned time of the day's sessions not done yet (a missed one is not left to do).
  const doneCount = $derived(todaySessions.filter(doneAsPlanned).length);
  const leftMinutes = $derived(todaySessions.filter((s) => !isExecuted(s.status) && s.status !== "missed")
    .reduce((t, s) => t + (s.duration_min ?? 0), 0));
  const dayCount = $derived([`${doneCount} of ${todaySessions.length} done`,
    leftMinutes ? `${fmtDuration(leftMinutes)} left` : null].filter(Boolean).join(" · "));
  // A rest day points at the next session, so the screen still answers "what is next".
  const next = $derived(
    plan?.next_session ?? weeks.flatMap((w) => w.sessions ?? []).filter((s) => today && s.date > today)
      .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))[0] ?? null,
  );

  // A card's line beside its duration: its sport, its part, its distance while it is still to do, and
  // whether it is key; the day is said once above.
  const eyebrow = (s, todo) => [SPORT_LABEL[s.sport] ?? "Session", s.part, todo ? distanceLine(s) : null,
    s.key ? "Key session" : null].filter(Boolean).join(" · ");
  // A run's shoe, on a line of its own under it, before it is done.
  const shoeOf = (s) => (s.shoe ? shoeLine(s.shoe, shoeWrites.sessions[s.id]) : "");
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

  // A desktop's columns, by the window's width (desk.js: two from 1280 px, then up to six), each a stack of
  // the cards `todayLayout` gives it (todayView.js). Below 1280 px, the phone's one column. The markup follows
  // them, not only the style, so the order a keyboard and a screen reader walk is the order on screen.
  const queries = new Map(TODAY_QUERIES.map((q) => [q, new MediaQuery(q)]));
  const count = $derived(todayColumns((q) => queries.get(q).current));
  const desk = $derived(count > 1);
  // What comes next, where a desktop has the room for it (a phone has the week's strip and the Calendar).
  const upcoming = $derived(desk ? comingUp(plan) : []);
  // The cards a wider window adds (todayMore.js), loaded once a window is wide enough for them; a load that
  // failed leaves them out. Until it lands, and until their reads do, each holds its place.
  let more = $state(null);
  let moreFailed = $state(false);
  $effect(() => {
    if (count < 3 || more || moreFailed) return;
    import("./todayMore.js").then((m) => { if (m?.TodayChart) more = m; else moreFailed = true; }, () => { moreFailed = true; });
  });
  // Whether the plan has a season, once its read has answered (SeasonCard); unknown until then.
  // Kept per refresh: a refresh asks again, so a read that failed, or a season the plan gained since, brings the
  // card back (the review of D284).
  let seasonAnswer = $state({ version: -1, has: null });
  const seasonShown = $derived(seasonAnswer.version === refreshVersion ? seasonAnswer.has : null);
  // Whether a card has something to show: a column left with none is not drawn (an empty track squeezed
  // the other columns, the code review of 12-11).
  const shown = (key) => {
    switch (key) {
      case "day": case "checkins": case "recent": case "empty": return true;
      case "week": return !!week;
      case "daily": return micro.length > 0;
      case "overnight": return !!readiness;
      case "ahead": return upcoming.length > 0;
      case "season": return hasPlan && !moreFailed && seasonShown !== false;
      default: return !moreFailed && !snapFailed && (!snap || isCard(snap.views?.[key]));
    }
  };
  const columns = $derived(!plan || weeks.length === 0 ? [["empty", "checkins"]] : todayLayout(count, shown));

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
  const figuresShown = $derived(!!(planned || !weekHasSessions || doneTime || aimed));
  // The role's chip names what it is: "Hold week" (WEEK_ROLE's word; "Off week" already says it).
  const roleName = (r) => {
    const word = WEEK_ROLE[r] ?? r;
    return /week$/i.test(word) ? word : `${word} week`;
  };

  // The week's note, last in its card: two lines, and "More" only when it holds more than two. It is
  // measured clamped, so a note that fits draws no button, and again when the card's width changes.
  let noteEl = $state(null);
  let noteOpen = $state(false);
  let noteLong = $state(false);
  $effect(() => {
    const el = noteEl;
    void role?.intent;
    if (!el) return;
    const measure = () => { if (!el.classList.contains("open")) noteLong = el.scrollHeight > el.clientHeight + 1; };
    measure();
    // Again once the display font has loaded: the text reflows inside the same clamped box, which
    // fires no resize (the code review of 12-02).
    document.fonts?.ready.then(measure);
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  });
</script>

{#snippet checkIns()}
  <!-- The day's check-ins, and the question about a hard session; each card names itself. -->
  <div class="checkins"><Inbox /><EffortAsk {today} {refreshVersion} /></div>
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

{#snippet theDay()}
  {#if daySessions.length}
    <!-- The day, said once, and how much of it is done; then its sessions, one card each. -->
    <div class="dayhead">
      <h2 class="daytitle" id="day-h">{fmtDate(today)}</h2>
      {#if todaySessions.length > 1}<span class="daycount tnum">{dayCount}</span>{/if}
    </div>
    <ul class="days" aria-labelledby="day-h">
      {#each daySessions as s (s.id)}
        {@const executed = isExecuted(s.status) || s.status === "missed"}
        <!-- A finished session states what was done (its recorded time), as the session it opens does. -->
        {@const time = durationParts(finished(s) ? (s.actual_duration_min ?? s.duration_min) : s.duration_min)}
        {@const shoe = executed ? "" : shoeOf(s)}
        {@const live = underWay(s.id)}
        <li>
          <!-- One session: a compact card, the same for every session of the day and as tall as the
               tallest of them, opening it; a strength session under way opens at the set it is on. -->
          <button type="button" class="tile" class:done={finished(s)} data-session={s.id}
                  onclick={() => openSession(s.id, { log: live && s.sport === "strength" })}>
            <span class="ttext">
              <span class="ttitle">{displayTitle(s.title)}</span>
              <span class="tfoot">
                {#if time}<span class="tdur tnum"><span class="tv">{time.value}</span><span class="tu">{time.unit}</span></span>{/if}
                <span class="teye">{eyebrow(s, !executed)}</span>
                <!-- Done is the card's own surface and a tick after its line, not a badge that wraps onto a
                     line of its own (the owner, 12-02: a Done chip on a green card says it twice), and not
                     before the time, which would push it out of line with the cards above and below. -->
                {#if finished(s)}<span class="tick" role="img" aria-label="Done"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 8.4 7 10.8l4.5-5.6" /></svg></span>{/if}
                {#if live}<StatusBadge logging={{}} />
                {:else if executed && !finished(s)}<StatusBadge status={s.status} />{/if}
              </span>
              {#if shoe}<span class="tshoe">{shoe}</span>{/if}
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
              <!-- One string: Svelte drops the space that opens a block's text, so " · " read "Dec· 30 km". -->
              <span class="next-date">{[fmtDate(next.date), distanceLine(next)].filter(Boolean).join(" · ")}</span>
              {#if next.shoe}<span class="next-date">{shoeLine(next.shoe, shoeWrites.sessions[next.id])}</span>{/if}
            </span>
          </div>
          <Button variant="primary" full onclick={() => openSession(next.id)}>Open next session</Button>
        </div>
      {/if}
    </section>
  {/if}
{/snippet}

{#snippet theWeek()}
  {#if week}
    <!-- The week: its title, role and count on one line; its planned and done time; its days; then the
         plan's note on it. The count is the sessions done, in words (a bar beside it said it again, the
         design critics of 2026-12-02); the strip's legend counts the key ones. -->
    <section class="card week" aria-labelledby="week-h">
      <div class="weekhead">
        <div class="wname">
          <h2 class="wtitle" id="week-h">This week</h2>
          {#if role}<span class="role-tag"><span class="sr">{"Week role: "}</span>{roleName(role.role)}</span>{/if}
        </div>
        {#if weekHasSessions}{@const c = weekCompletion(week)}<span class="wcount tnum">{c.done} of {c.total} done</span>{/if}
      </div>
      {#if figuresShown}
        <div class="totals">
          {#if planned}<FigureBlock value={planned.value} unit={planned.unit}
                                    caption={untimed ? `Planned, plus ${untimed} untimed` : "Planned"} size="normal" />
          {:else if !weekHasSessions}<FigureBlock value="–" caption="No planned time" size="normal" />{/if}
          {#if doneTime}<FigureBlock value={doneTime.value} unit={doneTime.unit} caption="Trained" size="normal" />{/if}
          {#if aimed}<FigureBlock value={aimed.value} unit={aimed.unit} caption="Hours aimed for" size="normal" />{/if}
        </div>
      {/if}
      {#if weekHasSessions || (week.unplanned ?? []).length}<TrainingWeekStrip {week} {today} />{/if}
      {#if role?.intent}
        <!-- The week's intent, the plan's words beside the week they are about, as the plan wrote them. -->
        <div class="note">
          <p id="week-note" class:open={noteOpen} bind:this={noteEl}>{asLine(role.intent)}</p>
          {#if noteLong}
            <button type="button" class="more" aria-expanded={noteOpen} aria-controls="week-note"
                    onclick={() => (noteOpen = !noteOpen)}>{noteOpen ? "Less" : "More"}</button>
          {/if}
        </div>
      {/if}
    </section>
  {/if}
{/snippet}

{#snippet dailyWork()}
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
            <button class="mtitle" class:done onclick={() => openSession(s.id, { log: underWay(s.id) && s.sport === "strength" })}>{displayTitle(s.title)}</button>
            {#if s.duration_min}<span class="mdur tnum">{fmtDuration(s.duration_min)}</span>{/if}
            <!-- A tick that did not land (interactions.writeErrors): it is taken back, and says so. -->
            {#if tickError}<p class="merror" role="alert">{tickError}</p>{/if}
          </li>
        {/each}
      </ul>
    </section>
  {/if}
{/snippet}

{#snippet overnight()}
  {#if readiness}<ReadinessPanel {readiness} />{/if}
{/snippet}

{#snippet ahead()}
  {#if upcoming.length}<ComingUp sessions={upcoming} />{/if}
{/snippet}

{#snippet card(key)}
  {#if key === "day"}{@render theDay()}
  {:else if key === "empty"}
    <!-- No plan yet: the server sends no plan when the athlete has neither a stored week nor a week's role,
         and else always the present week. The check-ins still show: Claude may ask before it writes the
         first plan. -->
    <section class="card rest-card" aria-labelledby="empty-h">
      {@render dayFrame("No plan yet", "No training weeks are planned yet.", "empty-h", "empty")}
    </section>
  {:else if key === "checkins"}{@render checkIns()}
  {:else if key === "week"}{@render theWeek()}
  {:else if key === "daily"}{@render dailyWork()}
  {:else if key === "recent"}<RecentActivities limit={5} />
  {:else if key === "overnight"}{@render overnight()}
  {:else if key === "ahead"}{@render ahead()}
  {:else if key === "season"}
    {#if more}<more.SeasonCard {refreshVersion} onseason={(has) => (seasonAnswer = { version: refreshVersion, has })} />
    {:else}<div class="card hold season" aria-hidden="true"></div>{/if}
  {:else if more}<more.TodayChart id={key} {snap} />
  {:else}<div class="card hold chart" aria-hidden="true"></div>
  {/if}
{/snippet}

<!-- The page: the columns `todayLayout` gives the window (todayView.js), each a stack of its cards in the
     phone's order: on a phone and up to 1280 px one column, the day, its check-ins, the week, the daily work,
     recent activities and Overnight; a desktop's stacks (DESIGN.md, "Desktop") from two columns to five. -->
<div class="page" class:desk={desk && columns.length > 1} style:--cols={columns.length}>
  {#each columns as col, i (i)}
    <div class="col">
      {#each col as key (key)}{@render card(key)}{/each}
    </div>
  {/each}
</div>

<style>
  /* One column on a phone and up to 1280 px (UX-016): the phone's layout, centred on a wider screen.
     width: 100% is load-bearing: .page is a flex item of the column-flex .content, and the
     auto cross-margins that centre it cancel align-items: stretch, so without it the page
     would size to its content, and a long unbroken title could push it past the viewport. */
  .page { width: 100%; max-width: 640px; margin: 0 auto; min-width: 0; overflow-x: clip; }
  /* A column is a stack of cards 16 px apart. */
  .col { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  /* A desktop: the columns side by side, 24 px apart, as wide as the shell's column for Today (`--column`,
     so the cards' edges are the top bar's), each as tall as its own cards (top-aligned, never stretched to
     its neighbour's height: DESIGN.md, "Desktop"). */
  .page.desk { max-width: var(--column, 100%); display: grid; grid-template-columns: repeat(var(--cols), minmax(0, 1fr));
               align-items: start; gap: var(--space-5); }
  /* A card a wider window adds, its place held as tall as it will be while its code and read arrive. */
  .hold.chart { height: 416px; }
  .hold.season { height: 344px; }
  /* No gap of its own: the check-ins' live region is mounted even when empty, and a gap after it put
     12 px more above the first card than between any other two (Inbox spaces its error from its cards). */
  .checkins { display: flex; flex-direction: column; min-width: 0; }
  /* The check-ins keep their live region mounted even with nothing in it (so an answer's result is
     announced); on a quiet day their empty slot gives back the page's gap. */
  .checkins:not(:has(:global(.card), :global(.load-error))) { margin-top: calc(-1 * var(--space-4)); }
  .checkins:has(:global(.stack), :global(.load-error)) > :global([data-effort-ask]) { margin-top: var(--space-3); }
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
                word-spacing: var(--display-word-space); color: var(--ink-0); text-wrap: balance; }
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
  /* The day's count in the week meter's style, so the two counts read alike. */
  .daycount { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-1); text-align: right; }
  /* The day's cards, in the plan's order, each as tall as the tallest (rows of one fraction each), so
     none outweighs another (owner, 2026-11-22). */
  .days { list-style: none; margin: 0; padding: 0; display: grid; grid-auto-rows: 1fr; gap: var(--space-3); }
  .days > li { display: flex; min-width: 0; }
  /* A session: one compact card, the same for each, its photo curving out of the right edge. */
  .tile { position: relative; display: grid; grid-template-columns: minmax(0, 1fr) 124px; width: 100%; min-height: 72px;
          padding: 0; border: none; border-radius: var(--r-card); background: var(--surface); box-shadow: var(--shadow-card);
          text-align: left; cursor: pointer; overflow: hidden; }
  .tile.done { background: var(--done-surface); }
  .tile:hover .ttitle { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .ttext { display: flex; flex-direction: column; justify-content: center; gap: var(--space-1); min-width: 0;
           padding: var(--space-3) var(--space-3) var(--space-3) var(--space-4); }
  /* The title wraps to two lines at most, never cut at one. */
  .ttitle { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
            font: 700 var(--fs-num)/1.1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0);
            word-spacing: var(--display-word-space); overflow-wrap: anywhere; text-wrap: pretty; }
  .tfoot { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-1) var(--space-2); min-width: 0; }
  .tdur { display: inline-flex; align-items: baseline; gap: var(--space-1); }
  .tv { font: var(--fw-figure) var(--fs-num)/1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  /* The card's one small style: the duration's unit, the sport line and the shoe. */
  .tu, .teye, .tshoe { font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .teye, .tshoe { min-width: 0; overflow-wrap: anywhere; text-wrap: pretty; }
  .tphoto { position: relative; }
  /* A landscape photo (3:2) in a box of about the same shape, so the athlete stays whole; its left edge
     curves gently into the card, a quarter of the photo at most, never across the subject. */
  .tphoto > :global(.frame) { position: absolute; inset: 0; }
  .tphoto :global(picture) { clip-path: ellipse(100% 130% at 100% 50%); }
  /* Done: a tick in the done colour, closing the card's line. */
  .tick { align-self: center; display: inline-flex; width: 20px; height: 20px; flex: 0 0 auto; border-radius: 50%;
          background: var(--done); color: var(--surface); }
  .tick svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2;
              stroke-linecap: round; stroke-linejoin: round; }

  /* Rows: the daily work. */
  .rows { list-style: none; margin: var(--space-1) 0 0; padding: 0; display: flex; flex-direction: column; }
  .rows > li + li { border-top: 1px solid var(--divider); }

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

  /* The week: its head on one line (title, role, meter; the meter takes a line of its own only where the
     three do not fit), its time, its days, then its note. */
  .week { padding-bottom: var(--space-5); }
  .weekhead { display: flex; flex-wrap: wrap; align-items: center; column-gap: var(--space-2); min-height: 44px; }
  .wname { display: flex; align-items: center; gap: var(--space-2); min-width: 0; margin-right: auto; }
  .wcount { white-space: nowrap; font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-1); }
  .wtitle { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); white-space: nowrap; }
  /* The role in words ("Hold week") beside the title, not on a chip: DESIGN.md keeps chips to choosing. */
  .role-tag { flex: 0 0 auto; font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .role-tag::before { content: "·" / ""; margin-right: var(--space-2); }
  .totals { display: flex; flex-wrap: wrap; gap: var(--space-3) var(--space-6); margin: var(--space-2) 0 var(--space-4); }
  /* The week's intent, last: the plan's words in the card's prose, two lines and then "More". */
  .note { margin-top: var(--space-4); }
  .note p { margin: 0; font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere;
            display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
  .note p.open { display: block; }
  .more { display: block; min-width: 44px; min-height: 44px; margin-bottom: calc(-1 * var(--space-3)); padding: 0;
          border: none; background: none; cursor: pointer; text-align: left; font: 600 var(--fs-ui) var(--font-ui);
          color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .more:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

</style>
