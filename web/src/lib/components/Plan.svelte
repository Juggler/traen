<script>
  // The Plan screen (P3-SPEC, PR B; made shorter on the owner's word of 12-25): the plan above the
  // sessions, in the owner's order: what is due and open, the season, the weeks of the current phase and
  // the rules in force. An empty section is left out. Read-only: nothing here writes. It says what a plan
  // is read for; everything behind a line (a rule's reason, a phase's method, an open hypothesis, the
  // changes) is that item's entry in Memory, which the line opens.
  // Every text is the plan's own, rendered as text. Orange marks the current phase alone; a state is
  // said in words beside any colour (UX-014), a word, never a chip (DESIGN.md: chips only to choose).
  // Due and open leads with the one thing the athlete does here, the check-ins that wait, and folds
  // the plan's gaps into one line: they are the athlete's Claude's to fill, and the weeks below say
  // which have no role (the design audit of 2026-12-03 found Plan opening on bookkeeping).
  import { dueState, dueText, goalWhen, hasLine, measureLine, weekFacts } from "../planScreen.js";
  import { routeHash } from "../routes.js";
  import SeasonLine from "./SeasonLine.svelte";
  import { weekTitle } from "../weekView.js";
  import { dayRange, fmtDate, weekDates } from "../dates.js";
  import { asLine, capitalised, count, roleLabel } from "../words.js";

  let { plan, waiting = 0, ontoday = () => {}, onweek = () => {} } = $props();

  let showGaps = $state(false);

  const season = $derived(plan.season);
  const dueNow = $derived(plan.due.filter((row) => row.state !== "gap"));
  const gaps = $derived(plan.due.filter((row) => row.state === "gap"));
  const memory = (at = null) => routeHash({ kind: "profile", sub: "memory", at });
  const empty = $derived(!plan.due.length && !season && !plan.weeks.length && !plan.rules.length);
  // A desktop's first column (DESIGN.md, "Desktop"): what is due and the season, or the empty plan's card.
  const leads = $derived(empty || !!(plan.due.length || waiting || season));
</script>

{#snippet chevron()}
  <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
{/snippet}

<div class="page">
  <div class="cols">
    <!-- What is due and the season; then its weeks, and the rules: the phone's order, in two or three columns
         on a desktop (the groups, `.grp`, see the style). -->
    {#if leads}
      <div class="col">
        {#if empty}
          <section class="card" aria-labelledby="plan-empty-h">
            <h2 id="plan-empty-h">No plan above the sessions yet</h2>
            <p class="body">Goals, phases, weeks and rules show here once your Claude writes them.</p>
          </section>
        {/if}

        {#if plan.due.length || waiting}<div class="grp">
          <section class="card" aria-labelledby="plan-due-h">
            <h2 id="plan-due-h">Due and open</h2>
            <ul class="rows">
              {#if waiting}
                <li class="due">
                  <span class="ititle">{count(waiting, "check-in waits", "check-ins wait")} on you</span>
                  <button type="button" class="go" onclick={ontoday}>Today<span aria-hidden="true">{" ›"}</span></button>
                </li>
              {/if}
              {#each dueNow as row, i (row.kind + (row.item_id ?? row.iso_week ?? row.gap_from) + i)}
                {#if row.item_id}
                  <li class="due"><a class="to" href={memory(row.item_id)}>
                    <span class="ititle">{dueText(row)}</span><span class="state">{dueState(row)}</span>{@render chevron()}
                  </a></li>
                {:else}
                  <li class="due"><span class="ititle">{dueText(row)}</span><span class="state">{dueState(row)}</span></li>
                {/if}
              {/each}
              {#if gaps.length}
                <li class="gaps">
                  <div class="due">
                    <span class="ititle">{count(gaps.length, "gap")} in the plan</span>
                    <button type="button" class="go" aria-expanded={showGaps} aria-controls="plan-gaps"
                            onclick={() => (showGaps = !showGaps)}>{showGaps ? "Hide" : "Show"}</button>
                  </div>
                  {#if showGaps}
                    <ul class="gaplist" id="plan-gaps">
                      {#each gaps as row, i (row.kind + (row.item_id ?? row.iso_week ?? row.gap_from) + i)}<li>{dueText(row)}</li>{/each}
                    </ul>
                  {/if}
                </li>
              {/if}
            </ul>
          </section>
        </div>{/if}

        {#if season}<div class="grp">
          <section class="card" aria-labelledby="plan-season-h">
            <!-- A plan of ongoing goals alone has no day to draw: its card is the goals'. -->
            <h2 id="plan-season-h">{hasLine(season) ? "Season" : "Goals"}</h2>
            {#if hasLine(season)}<SeasonLine {season} today={plan.today} />{/if}
            {#if season.phases.length}
              <ul class="rows">
                {#each season.phases as p (p.id)}
                  <li class="ph" class:cur={p.current}>
                    <a class="to" href={memory(p.id)}>
                      <span class="ititle">{p.title}</span>
                      {#if p.current}<span class="state now">Now</span>{:else}<span class="d tnum">{dayRange(p.starts_on, p.ends_on)}</span>{/if}
                      {@render chevron()}
                    </a>
                    {#if p.current}
                      <p class="d tnum">{dayRange(p.starts_on, p.ends_on)} · {count(p.weeks, "week")}</p>
                      {#if p.purpose}<p class="body">{asLine(p.purpose)}</p>{/if}
                    {/if}
                  </li>
                {/each}
              </ul>
            {/if}
            {#if season.goals.length}
              <!-- Named, so the goals read as their own list, not as phases out of date order (a December race
                   under January's phase, the critic of round 27). -->
              {#if hasLine(season)}<h3 class="subh" id="plan-goals-h">Goals</h3>{/if}
              <ul class="rows goals-list" aria-labelledby={hasLine(season) ? "plan-goals-h" : "plan-season-h"}>
                {#each season.goals as g (g.id)}
                  <li>
                    <a class="to" href={memory(g.id)}>
                      <!-- The line's mark beside an event alone: an ongoing goal stands on no day of it. -->
                      <span class="ititle">{#if g.on}<svg class="gmark" class:a={g.priority === "A"} viewBox="0 0 12 10" aria-hidden="true"><path d="M6 1 11 9H1z" /></svg>{/if}{g.title}</span>
                      <span class="state tnum">{goalWhen(g)}</span>{@render chevron()}
                    </a>
                    <p class="sub">{g.on ? "" : `${capitalised(g.goal_type)} · `}Target: {g.target}</p>
                    {#each g.measures as m, i (i)}<p class="sub tnum">{measureLine(m)}</p>{/each}
                    {#if g.measures.length && plan.thresholds_note}<p class="sub">{plan.thresholds_note}</p>{/if}
                  </li>
                {/each}
              </ul>
            {/if}
          </section>
        </div>{/if}
      </div>
    {/if}
    <div class="col">
      {#if plan.weeks.length}
        <div class="grp">
          <section class="card" aria-labelledby="plan-weeks-h">
            <h2 id="plan-weeks-h">Weeks of {plan.current_phase}</h2>
            <ul class="rows">
              {#each plan.weeks as w (w.iso_week)}
                {@const title = weekTitle(w, plan.today)}
                <li>
                  <button type="button" class="wk" onclick={() => onweek(w.start_date)}
                          aria-label="{title}, {weekDates(w)}: {roleLabel(w.role)}. Open it in the Calendar">
                    <span class="wmain">
                      <!-- Named as the Calendar names it (This week, Next week, Week 51), its days beside the name. -->
                      <span class="line"><span class="wname"><span class="ititle">{title}</span><span class="d tnum">{weekDates(w)}</span></span><span class="state">{roleLabel(w.role)}</span></span>
                      <!-- This week's intent whole, the other weeks' first lines: each week's is on the Calendar, a tap away. -->
                      {#if w.intent}<span class="body" class:clamp={w.start_date > plan.today || w.end_date < plan.today}>{asLine(w.intent)}</span>{/if}
                      <!-- Each fact whole: a narrow line breaks after the dot, never inside "10 sessions drafted". -->
                      <span class="nums tnum">{#each weekFacts(w) as fact, i (i)}{i ? "\u00a0· " : ""}<span class="fact">{fact}</span>{/each}</span>
                    </span>
                    {@render chevron()}
                  </button>
                </li>
              {/each}
            </ul>
            <p class="cap">Planned and done time for each week are on the Calendar.</p>
          </section>
        </div>
      {/if}
      <div class="grp">
        {#if plan.rules.length}
          <section class="card" aria-labelledby="plan-rules-h">
            <h2 id="plan-rules-h">Rules</h2>
            <ul class="rows">
              {#each plan.rules as r (r.id)}
                <li>
                  <a class="to rule" href={memory(r.id)}>
                    <span class="wmain"><span class="ititle">{r.title}</span>{#if r.limit}<span class="body clamp">{asLine(r.limit)}</span>{/if}</span>
                    {@render chevron()}
                  </a>
                </li>
              {/each}
            </ul>
          </section>
        {/if}
        <a class="card to everything" href={memory()}>
          <span class="wmain"><span class="ititle">Everything your coach remembers</span>
            <span class="body">What you told it, its notes, reviews, tests and changes</span></span>
          {@render chevron()}
        </a>
      </div>
    </div>
  </div>

  {#if plan.unreadable}
    <p class="cap foot">{count(plan.unreadable, "item")} could not be read and {plan.unreadable === 1 ? "is" : "are"} left out.</p>
  {/if}
</div>

<style>
  /* The shell's column (`--column`, desk.js: 640 px up to a desktop's), centred; the columns below key on
     this width, not the window's (UX-016). */
  .page { width: 100%; max-width: var(--column, 640px); margin: 0 auto; display: flex; flex-direction: column;
          gap: var(--space-4); min-width: 0; overflow-x: clip; container-type: inline-size; }
  .cols, .col, .grp { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  /* A desktop's stacks, each from the top and as long as its own cards. Two from 880 px, what is due with the
     season and the rest; from 1500 px the rest parts into the weeks and the rules, and from 2100 px what is due
     from the season, so a column keeps about 480 px or more (DESIGN.md, "Desktop"). A stack parts by giving up
     its box (`display: contents`), so each group stands as a column of its own in the phone's order (the grid
     flows by column). */
  @container (min-width: 880px) {
    .cols { display: grid; grid-template-columns: minmax(0, 640px); justify-content: center; gap: var(--space-5); align-items: start; }
    .cols:has(> .col + .col) { grid-template-columns: none; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr);
                               justify-content: stretch; }
  }
  @container (min-width: 1500px) {
    .cols > .col + .col { display: contents; }
  }
  @container (min-width: 2100px) {
    .cols:has(> .col + .col) > .col { display: contents; }
  }
  .card { padding: var(--space-4) var(--space-5) var(--space-3); }
  h2 { margin: 0 0 var(--space-2); font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .rows { list-style: none; margin: 0; padding: 0; }
  .rows > li { padding: var(--space-3) 0; min-width: 0; }
  .rows > li + li { border-top: 1px solid var(--divider); }
  .line { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); min-width: 0; }
  .ititle { font: 600 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; min-width: 0; }
  .body { margin: var(--space-1) 0 0; font: 400 var(--fs-ui)/1.45 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .sub { margin: var(--space-1) 0 0; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .cap { margin: var(--space-2) 0 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .foot { text-align: center; }
  .d, .nums { margin: 0; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); }
  /* A state is a word at the row's end in the quiet ink, never a chip and never an alarm: what is due
     is the athlete's Claude's to settle. The current phase's Now takes ink, its bar the orange. */
  .state { flex: 0 0 auto; font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .state.now { color: var(--ink-0); }
  /* A long text says its first two lines (a screen reader hears it whole); its entry in Memory says it all. */
  .clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
  /* A row that opens its item's entry in Memory, or a week in the Calendar, ends in a chevron. */
  .to { display: flex; align-items: center; gap: var(--space-3); flex: 1 1 auto; min-width: 0; min-height: 44px;
        margin: calc(-1 * var(--space-2)) 0; padding: var(--space-2) 0; color: inherit; text-decoration: none; border-radius: var(--r-tag); }
  .to .ititle { flex: 1 1 auto; }
  .to:hover .ititle { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .to:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .to .wmain { flex: 1 1 auto; }
  .everything { margin: 0; padding: var(--space-4) var(--space-5); border-radius: var(--r-card); }

  /* Due and open */
  .due { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  /* What is due says its first two lines; the whole is in the item's entry. */
  .due .ititle { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
  .go { flex: 0 0 auto; min-height: 44px; min-width: 44px; padding: 0 var(--space-2); margin: calc(-1 * var(--space-2)) calc(-1 * var(--space-2)) calc(-1 * var(--space-2)) 0;
        border: none; background: none; cursor: pointer; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0);
        text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; border-radius: var(--r-bar); }
  .gaplist { margin: 0 0 var(--space-1); padding: 0 0 0 var(--space-4); font: 400 var(--fs-small)/1.6 var(--font-ui);
             color: var(--ink-1); }
  .go:focus-visible, .wk:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* The season: its line is SeasonLine's; the goals' marks beside their names. */
  .gmark { width: 12px; height: 10px; margin-right: var(--space-2); fill: none; stroke: var(--ink-0); stroke-width: 1.5; vertical-align: 0; }
  .gmark.a { fill: var(--ink-0); }
  .ph.cur { background: var(--surface-2); border-radius: var(--r-inner); padding: var(--space-3); margin: var(--space-1) calc(-1 * var(--space-3)); }
  .ph.cur + li { border-top: none; }
  .subh { margin: var(--space-3) 0 0; padding-top: var(--space-3); border-top: 1px solid var(--divider);
          font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .goals-list { margin-top: 0; }

  /* Weeks: each opens its week in the Calendar. */
  .wk { display: grid; grid-template-columns: minmax(0, 1fr) 18px; gap: var(--space-1) var(--space-3); align-items: start;
        width: 100%; min-height: 44px; padding: 0; border: none; background: none; text-align: left; cursor: pointer; color: inherit;
        border-radius: var(--r-tag); }
  .wk:hover .ititle, .wk:hover .body { text-decoration: underline; text-decoration-thickness: 1px; }
  .wname { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--space-2); min-width: 0; }
  .wname .d { white-space: nowrap; }
  .wmain { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .wmain .body { margin: 0; }
  .fact { white-space: nowrap; }
  .chev { flex: 0 0 auto; width: 18px; height: 18px; align-self: center; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
