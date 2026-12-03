<script>
  // The Plan screen (P3-SPEC, PR B): the plan above the sessions, in the owner's order: what is due
  // and open, the season, the weeks of the current phase, what is in force, the gates, the open
  // hypotheses, and the changes. An empty section is left out. Read-only: nothing here writes.
  // Every text is the plan's own, rendered as text. Orange marks the current phase alone; a state is
  // said in words beside any colour (UX-014), a word, never a chip (DESIGN.md: chips only to choose).
  // Due and open leads with the one thing the athlete does here, the check-ins that wait, and folds
  // the plan's gaps into one line: they are the athlete's Claude's to fill, and the weeks below say
  // which have no role (the design audit of 2026-12-03 found Plan opening on bookkeeping).
  import { changeWhen, checkDay, dueState, dueText, fieldValue, measureLine, ruleTag, reviewText, setByLabel, sportsText, timeline, timelineLabel, weekFacts, weekName, weekNumber } from "../planScreen.js";
  import { dayRange, fmtDate, weekDates } from "../dates.js";
  import { count, roleLabel } from "../words.js";

  let { plan, waiting = 0, ontoday = () => {}, onweek = () => {} } = $props();

  const SHOWN = 10;
  let allChanges = $state(false);
  let showGaps = $state(false);

  const season = $derived(plan.season);
  const line = $derived(season ? timeline(season, plan.today) : null);
  const current = $derived(season?.phases.find((p) => p.current) ?? null);
  const changes = $derived(allChanges ? plan.changes : plan.changes.slice(0, SHOWN));
  const hidden = $derived(plan.changes.length - SHOWN);
  const dueNow = $derived(plan.due.filter((row) => row.state !== "gap"));
  const gaps = $derived(plan.due.filter((row) => row.state === "gap"));
  const empty = $derived(!plan.due.length && !season && !plan.weeks.length && !plan.rules.length
                         && !plan.gates.length && !plan.hypotheses.length && !plan.changes.length);
</script>

{#snippet measures(list, afterTheFact)}
  {#if list.length}
    <div class="meas">
      <table>
        <thead><tr><th scope="col">Measure</th><th scope="col">When written</th><th scope="col">Today</th></tr></thead>
        <tbody>
          {#each list as m, i (i)}
            <tr>
              <th scope="row">{m.label}</th>
              <td class="tnum" class:note={!m.then && m.then_note}>{m.then ?? m.then_note ?? "–"}</td>
              <td class="tnum">{m.today ?? "–"}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <p class="cap">
        {#if afterTheFact}Recorded after the fact: no values from when it was written.
        {:else if list.some((m) => m.then_on)}When written: {fmtDate(list.find((m) => m.then_on).then_on)}.{/if}
        Today’s value shows for a threshold only.{#if plan.thresholds_note} {plan.thresholds_note}{/if}
      </p>
    </div>
  {/if}
{/snippet}

<div class="page">
  {#if empty}
    <section class="card" aria-labelledby="plan-empty-h">
      <h2 id="plan-empty-h">No plan above the sessions yet</h2>
      <p class="body">Goals, phases, weeks, gates and rules show here once your Claude writes them.</p>
    </section>
  {/if}

  {#if plan.due.length || waiting}
    <section class="card" aria-labelledby="plan-due-h">
      <h2 id="plan-due-h">Due and open</h2>
      <ul class="rows">
        {#if waiting}
          <li class="due">
            <span class="ititle">{count(waiting, "check-in waits", "check-ins wait")} on you</span>
            <button type="button" class="go" onclick={ontoday}>Today<span aria-hidden="true"> ›</span></button>
          </li>
        {/if}
        {#each dueNow as row, i (row.kind + (row.item_id ?? row.iso_week ?? row.gap_from) + i)}
          <li class="due"><span class="ititle">{dueText(row)}</span><span class="state">{dueState(row)}</span></li>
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
  {/if}

  {#if season}
    <section class="card" aria-labelledby="plan-season-h">
      <h2 id="plan-season-h">Season</h2>
      <div class="tl" role="img" aria-label={timelineLabel(season, plan.today)}>
        <div class="months" aria-hidden="true">
          {#each line.ticks as t (t.key)}<span style:left="{t.left}%">{t.label}</span>{/each}
        </div>
        <div class="track" aria-hidden="true">
          {#each line.phases as p (p.id)}<span class="bar" class:cur={p.current} style:left="{p.left}%" style:width="{p.width}%"></span>{/each}
          <span class="todayline" style:left="{line.today}%"></span>
        </div>
        <div class="goals" aria-hidden="true">
          {#each line.goals as g (g.id)}
            <svg class="mark" class:a={g.priority === "A"} style:left="{g.left}%" viewBox="0 0 12 10"><path d="M6 1 11 9H1z" /></svg>
          {/each}
        </div>
        <div class="todayrow" aria-hidden="true">
          <span class="nowlabel" style:left="{line.today}%" class:end={line.today > 70}>Today</span>
        </div>
      </div>
      {#if season.phases.length}
        <ul class="rows">
          {#each season.phases as p (p.id)}
            <li class="ph" class:cur={p.current}>
              <div class="line">
                <span class="ititle">{p.title}</span>
                {#if p.current}<span class="state now">Now</span>{:else}<span class="d tnum">{dayRange(p.starts_on, p.ends_on)}</span>{/if}
              </div>
              {#if p.current}
                <p class="d tnum">{dayRange(p.starts_on, p.ends_on)} · {count(p.weeks, "week")}</p>
                {#if p.purpose}<p class="body">{p.purpose}</p>{/if}
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
      {#if season.goals.length}
        <ul class="rows goals-list" aria-label="Goals">
          {#each season.goals as g (g.id)}
            <li>
              <div class="line">
                <span class="ititle"><svg class="gmark" class:a={g.priority === "A"} viewBox="0 0 12 10" aria-hidden="true"><path d="M6 1 11 9H1z" /></svg>{g.title}</span>
                <span class="state tnum">{g.priority} · {fmtDate(g.on)}</span>
              </div>
              <p class="sub">Target: {g.target}</p>
              {#each g.measures as m, i (i)}<p class="sub tnum">{measureLine(m)}</p>{/each}
              {#if g.measures.length && plan.thresholds_note}<p class="sub">{plan.thresholds_note}</p>{/if}
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  {/if}

  {#if plan.weeks.length}
    <section class="card" aria-labelledby="plan-weeks-h">
      <h2 id="plan-weeks-h">Weeks of {plan.current_phase}</h2>
      <ul class="rows">
        {#each plan.weeks as w (w.iso_week)}
          {@const name = weekName(w, plan.weeks)}
          <li>
            <button type="button" class="wk" onclick={() => onweek(w.start_date)}
                    aria-label="Week {weekNumber(w.iso_week)}, {weekDates(w)}{name ? `, ${name.toLowerCase()}` : ""}: {roleLabel(w.role)}. Open it in the Calendar">
              <span class="n"><span>W{weekNumber(w.iso_week)}</span><small>{weekDates(w)}</small></span>
              <span class="wmain">
                <span class="line"><span class="ititle">{name}</span><span class="state">{roleLabel(w.role)}</span></span>
                {#if w.intent}<span class="body">{w.intent}</span>{/if}
                <!-- Each fact whole: a narrow line breaks after the dot, never inside "10 sessions drafted". -->
                <span class="nums tnum">{#each weekFacts(w) as fact, i (i)}{i ? "\u00a0· " : ""}<span class="fact">{fact}</span>{/each}</span>
              </span>
              <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
            </button>
          </li>
        {/each}
      </ul>
      <p class="cap">Planned and done time for each week are on the Calendar.</p>
    </section>
  {/if}

  {#if plan.rules.length}
    <section class="card" aria-labelledby="plan-force-h">
      <h2 id="plan-force-h">In force</h2>
      <ul class="rows">
        {#each plan.rules as r (r.id)}
          <li>
            <div class="line"><span class="ititle">{r.title}</span><span class="state">{ruleTag(r)}</span></div>
            <dl class="kv">
              <dt>Set by</dt><dd>{setByLabel(r.set_by)}</dd>
              <dt>Sports</dt><dd>{sportsText(r)}</dd>
              {#if r.phase_title}<dt>Phase</dt><dd>{r.phase_title}</dd>{/if}
              <dt>Lifts when</dt><dd>{r.lifts_when}</dd>
              <dt>Review</dt><dd>{reviewText(r)}</dd>
            </dl>
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if plan.gates.length}
    <section class="card" aria-labelledby="plan-gates-h">
      <h2 id="plan-gates-h">Gates</h2>
      <ul class="rows">
        {#each plan.gates as g (g.id)}
          <li>
            <div class="line"><span class="ititle">{g.title}</span><span class="state">{checkDay(g.due_on)}</span></div>
            {#if g.about}<p class="sub">About {g.about}</p>{/if}
            <p class="body">{g.check}</p>
            <dl class="kv">
              <dt>If it passes</dt><dd>{g.if_pass}</dd>
              <dt>If not</dt><dd>{g.if_not}</dd>
            </dl>
            {@render measures(g.measures, g.after_the_fact)}
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if plan.hypotheses.length}
    <section class="card" aria-labelledby="plan-hyp-h">
      <h2 id="plan-hyp-h">Open hypotheses</h2>
      <ul class="rows">
        {#each plan.hypotheses as h (h.id)}
          <li>
            <div class="line"><span class="ititle">{h.claim}</span><span class="state">{checkDay(h.check_on)}</span></div>
            <dl class="kv">
              <dt>Would change it</dt><dd>{h.would_change}</dd>
              {#if h.measures.length}<dt>Measures</dt><dd>{#each h.measures as m, i (i)}<span class="mline tnum">{measureLine(m)}</span>{/each}</dd>{/if}
            </dl>
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if plan.changes.length}
    <section class="card" aria-labelledby="plan-changes-h">
      <h2 id="plan-changes-h">Changes</h2>
      <ul class="rows" id="plan-changes-list">
        {#each changes as c, i (c.item_id + c.on + i)}
          <li class="chg">
            <span class="when">{changeWhen(c)}{c.withdrawn ? " · Withdrawn" : c.created ? " · Added" : ""}</span>
            <p class="ititle">{c.label}</p>
            <p class="body">{c.reason}</p>
            {#if c.fields.length}
              <dl class="diff">
                {#each c.fields as f (f.field)}
                  <dt>{f.field}</dt>
                  <dd><span class="was"><span class="sr">Before: </span>{fieldValue(f.before)}</span>
                      <span class="is"><span class="sr">After: </span>{fieldValue(f.after)}</span></dd>
                {/each}
              </dl>
            {/if}
          </li>
        {/each}
      </ul>
      {#if hidden > 0}
        <button type="button" class="more" aria-expanded={allChanges} aria-controls="plan-changes-list"
                onclick={() => (allChanges = !allChanges)}>
          {allChanges ? "Fewer changes" : `All changes (${plan.changes.length})`}
        </button>
      {/if}
      {#if allChanges && plan.changes_total > plan.changes.length}
        <p class="cap">The latest {plan.changes.length} of {plan.changes_total} changes.</p>
      {/if}
    </section>
  {/if}

  {#if plan.unreadable}
    <p class="cap foot">{count(plan.unreadable, "item")} could not be read and {plan.unreadable === 1 ? "is" : "are"} left out.</p>
  {/if}
</div>

<style>
  /* One column at every width, centred, as Today (UX-016). */
  .page { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column;
          gap: var(--space-4); min-width: 0; overflow-x: clip; }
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
  .d, .nums { font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); }
  /* A state is a word at the row's end in the quiet ink, never a chip and never an alarm: what is due
     is the athlete's Claude's to settle. The current phase's Now takes ink, its bar the orange. */
  .state { flex: 0 0 auto; font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .state.now { color: var(--ink-0); }

  /* Due and open */
  .due { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .go { flex: 0 0 auto; min-height: 44px; min-width: 44px; padding: 0 var(--space-2); margin: calc(-1 * var(--space-2)) calc(-1 * var(--space-2)) calc(-1 * var(--space-2)) 0;
        border: none; background: none; cursor: pointer; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0);
        text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; border-radius: var(--r-bar); }
  .gaplist { margin: 0 0 var(--space-1); padding: 0 0 0 var(--space-4); font: 400 var(--fs-small)/1.6 var(--font-ui);
             color: var(--ink-1); }
  .go:focus-visible, .more:focus-visible, .wk:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* The season's line: months, the phases as bars (the current one orange), today, the goals. */
  .tl { position: relative; margin: var(--space-2) 0 var(--space-3); }
  .months, .todayrow { position: relative; height: 18px; }
  .goals { position: relative; height: 14px; }
  .months span { position: absolute; top: 0; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .track { position: relative; height: 16px; margin: var(--space-1) 0; }
  .bar { position: absolute; top: 0; height: 16px; border-radius: var(--r-bar); background: var(--ink-3);
         box-shadow: inset 0 0 0 1px var(--surface); }
  .bar.cur { background: var(--accent); }
  .todayline { position: absolute; top: -6px; bottom: -6px; width: 2px; margin-left: -1px; background: var(--ink-0); border-radius: 1px; }
  .mark { position: absolute; top: 2px; width: 12px; height: 10px; margin-left: -6px; fill: none; stroke: var(--ink-0); stroke-width: 1.5; }
  .mark.a, .gmark.a { fill: var(--ink-0); }
  .nowlabel { position: absolute; top: 0; margin-left: 4px; font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-0); white-space: nowrap; }
  .nowlabel.end { transform: translateX(-100%); margin-left: -4px; }
  .gmark { width: 12px; height: 10px; margin-right: var(--space-2); fill: none; stroke: var(--ink-0); stroke-width: 1.5; vertical-align: 0; }
  .ph.cur { background: var(--surface-2); border-radius: var(--r-inner); padding: var(--space-3); margin: var(--space-1) calc(-1 * var(--space-3)); }
  .ph.cur + li { border-top: none; }
  .goals-list { margin-top: var(--space-2); border-top: 1px solid var(--divider); }

  /* Weeks: each opens its week in the Calendar. */
  .wk { display: grid; grid-template-columns: 56px minmax(0, 1fr) 18px; gap: var(--space-1) var(--space-3); align-items: start;
        width: 100%; min-height: 44px; padding: 0; border: none; background: none; text-align: left; cursor: pointer; color: inherit;
        border-radius: var(--r-tag); }
  .wk:hover .ititle, .wk:hover .body { text-decoration: underline; text-decoration-thickness: 1px; }
  .n { display: flex; flex-direction: column; font: 700 var(--fs-ui) var(--font-ui); color: var(--ink-0); }
  .n small { font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .wmain { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .wmain .body { margin: 0; }
  .fact { white-space: nowrap; }
  .chev { width: 18px; height: 18px; align-self: center; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }

  /* Rules, gates, hypotheses: their fields as a short list. */
  .kv { display: grid; grid-template-columns: minmax(84px, 30%) minmax(0, 1fr); gap: var(--space-1) var(--space-3); margin: var(--space-2) 0 0; }
  .kv dt { font: 600 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .kv dd { margin: 0; font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .mline { display: block; }
  .meas { margin-top: var(--space-2); border-radius: var(--r-inner); background: var(--surface-2); padding: var(--space-2) var(--space-3); }
  .meas table { width: 100%; border-collapse: collapse; font: 500 var(--fs-small) var(--font-ui); color: var(--ink-0); }
  .meas thead th { font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-2); text-align: right; padding-bottom: 2px; }
  .meas thead th:first-child, .meas tbody th { text-align: left; }
  .meas tbody th { font-weight: 500; overflow-wrap: anywhere; }
  .meas td.note { color: var(--ink-2); font-weight: 400; white-space: normal; }
  .meas td { text-align: right; padding: 3px 0 3px var(--space-3); white-space: nowrap; }

  /* Changes */
  .when { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .chg .ititle { display: block; margin: 0; }
  .diff { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: var(--space-1) var(--space-3); margin: var(--space-2) 0 0;
          font: 500 var(--fs-small)/1.4 var(--font-ui); }
  .diff dt { color: var(--ink-2); font-weight: 600; }
  .diff dd { margin: 0; display: flex; flex-direction: column; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
  .was { color: var(--ink-2); text-decoration: line-through; text-decoration-thickness: 1px; }
  .is { color: var(--ink-0); }
  .more { min-height: 44px; margin-top: var(--space-1); padding: 0 var(--space-1); border: none; background: none; cursor: pointer;
          font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px;
          text-decoration-thickness: 1px; border-radius: var(--r-bar); }
</style>
