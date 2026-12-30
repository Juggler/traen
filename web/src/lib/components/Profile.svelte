<script>
  // The Profile's overview: what the athlete trains for, their body as it stands, their shoes, and their injuries and
  // illnesses, a card each (DESIGN.md, principle 1). The payload is `ProfilePayload` (traen/pages/dashboard/profile.py).
  // The body is Garmin's newest readings, the figures Stats leads with, or what the athlete said where nothing newer
  // was measured; the thresholds are on Zones, beside the tables they set. A goal opens its entry in Memory, which
  // holds the rest of it.
  import Parts from "./Parts.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import ShoesCard from "./ShoesCard.svelte";
  import { spanLabel } from "../dates.js";
  import { goalLine, measureParts, untilParts } from "../planScreen.js";
  import { routeHash } from "../routes.js";
  import { asLine, capitalised, count, withoutIds } from "../words.js";
  let { profile, shoes = null, onzones = null } = $props();
  const uid = $props.id();

  // A day in the athlete's own form, as every screen writes one: "1 Jul" this year, "12 Mar 2025" before it (it read
  // "declared 2026-07-01" on each of five rows; the redesign's round 25).
  const day = (iso) => spanLabel(iso, iso, profile.today);

  const goals = $derived(profile?.goals ?? []);
  // How far off a race is: "23 weeks", "9 days", "Today"; nothing for one gone by, nor for a goal with no day.
  function until(g) {
    if (g.on === profile.today) return { value: "Today", unit: null };
    return g.on ? untilParts(profile.today, g.on) : null;
  }

  // Where the body's figures come from is said once, at the card's head; a row that differs from it says so itself.
  const body = $derived(profile?.body ?? []);
  const measured = $derived(body.some((row) => !row.stated));

  // Injuries and illnesses face the live record forward: the builder ordered them active, monitored, then resolved.
  const episodes = $derived(profile?.injuries ?? []);
  const statusLabel = { monitoring: "Monitoring", active: "Active", resolved: "Resolved" };
  const kindLabel = { injury: "Injury", illness: "Illness" };
  // An episode's onset or end as stored: a day in the screens' form, or the athlete's own words.
  const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
  const episodeDay = (value) => (!value ? "" : ISO_DAY.test(value) ? day(value) : capitalised(value));
</script>

{#snippet chevron()}
  <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
{/snippet}

<!-- A goal: its name, its day and how far off that is, then what the athlete aims at, or what the goal is for while
     they have said no target, and where its measures stand. A race the season is built for leads with the weeks to it,
     a key figure; the others say theirs in the text face. -->
{#snippet goal(g)}
  {@const left = until(g)}
  <a class="goal" class:lead={g.priority === "A"} href={routeHash({ kind: "profile", sub: "memory", at: g.id })}>
    <span class="gbody">
      <span class="gtitle">{g.title}</span>
      {#if left}
        <span class="left tnum">{#if left.unit}<span class="sr">{"in "}</span>{/if}<span class="num">{left.value}</span>{#if left.unit}<span class="unit">{` ${left.unit}`}</span>{/if}</span>
      {/if}
      <span class="gwhen tnum"><Parts parts={goalLine(g)} /></span>
      {#if g.target}
        <span class="gsay clamp"><span class="lbl">Target</span>{` ${capitalised(withoutIds(g.target))}`}</span>
      {:else if g.role}
        <span class="gsay for clamp">{asLine(g.role)}</span>
      {/if}
      {#each g.measures as m, i (i)}
        {@const parts = measureParts(m, day)}
        <span class="gsay fig tnum"><span class="lbl">{parts.label}</span>{parts.figure ? ` ${parts.figure}` : ""}<span class="beside">{parts.beside}</span></span>
      {/each}
    </span>
    {@render chevron()}
  </a>
{/snippet}

<!-- An injury or illness: its site, its onset and its end (the last day with symptoms, D221) in the two
     columns named once at the section's head (D214), its type and state in words under the site, and
     what the coach last wrote of it. -->
{#snippet episode(inj)}
  <div class="injury {inj.status}">
    <span class="injloc">{capitalised(inj.location)}</span>
    <span class="on tnum">{episodeDay(inj.onset)}</span>
    <span class="on tnum">{episodeDay(inj.ended)}</span>
    <span class="injmeta">{#if inj.kind}{kindLabel[inj.kind] ?? capitalised(inj.kind)}{" · "}{/if}<span
      class="injstatus {inj.status}">{statusLabel[inj.status] ?? inj.status}</span></span>
    {#if inj.note}<p class="injnote serif">{withoutIds(inj.note)}</p>{/if}
  </div>
{/snippet}

<div class="page">
  <div class="cols">
    {#if !profile}
      <p class="serif empty">Your athlete profile is not set up yet.</p>
    {:else}
      <div class="col">
        <section class="card" aria-labelledby="{uid}-goals">
          <SectionHeader title="Goals" id="{uid}-goals" />
          {#if goals.length}
            <ul class="goals">
              {#each goals as g (g.id)}<li>{@render goal(g)}</li>{/each}
            </ul>
          {:else if !profile.goals_unreadable}
            <p class="hint">No goals yet. Tell your coach what you are training for.</p>
          {/if}
          {#if profile.thresholds_note}<p class="hint">{profile.thresholds_note}</p>{/if}
          {#if profile.goals_unreadable}
            <p class="hint">{count(profile.goals_unreadable, "goal")} could not be read and {profile.goals_unreadable === 1 ? "is" : "are"} left out.</p>
          {/if}
        </section>

        {#if body.length || profile.you}
          <section class="card" aria-labelledby="{uid}-body">
            <!-- One grid: the label, the figure and the day it holds for, so the figures stand in one column and the
                 days in another. What a figure is read against, or whose word it is, is a line under it. -->
            <div class="table">
              <div class="thead">
                <SectionHeader title="Body" id="{uid}-body" />
                {#if body.length}<span class="source">{measured ? "From Garmin" : "From you"}</span>{/if}
              </div>
              {#each body as row (row.label)}
                <div class="stat">
                  <span class="sl">{row.label}</span>
                  <span class="sv tnum">{row.value}<span class="unit">{` ${row.unit}`}</span></span>
                  <span class="on tnum">{row.on === profile.today ? "Today" : row.on ? day(row.on) : ""}</span>
                  {#if row.usual}<span class="ssub tnum">Your usual is {row.usual}</span>
                  {:else if row.stated && measured}<span class="ssub">From you</span>{/if}
                </div>
              {/each}
              {#if profile.you}
                <div class="stat">
                  <span class="sl">You</span>
                  <span class="who tnum">{profile.you}</span>
                </div>
              {/if}
            </div>
            <button class="zoneslink" type="button" onclick={() => onzones?.()}>
              Thresholds and zones<span aria-hidden="true">{" →"}</span>
            </button>
          </section>
        {/if}
      </div>
    {/if}

    <div class="col">
      <!-- Always reachable, profile or not: the athlete's running shoes and how far each has run (WP45). -->
      <ShoesCard card={shoes} />

      {#if profile}
        <section class="card inj" aria-labelledby="{uid}-inj">
          <div class="episodes">
            <div class="thead">
              <SectionHeader title="Injuries and illnesses" id="{uid}-inj" />
              {#if episodes.length}<span class="colhead onset">Onset</span><span class="colhead ended">Ended</span>{/if}
            </div>
            {#each episodes as inj (inj.id)}{@render episode(inj)}{/each}
          </div>
          <!-- Whom to go to: nothing on the card is changed here (the owner ruled out health forms, D5). -->
          <p class="hint">{episodes.length ? "Kept by your coach. Tell it when something changes." : "None on record. Tell your coach when something hurts or you are ill."}</p>
        </section>
      {/if}
    </div>
  </div>
</div>

<style>
  .empty { padding: 40px; max-width: 44ch; }
  /* width: 100% pins this flex-item page root to its container; an auto cross-margin
     otherwise fit-content-sizes it and a wide descendant overflows the viewport on
     WebKit (see Today.svelte .page for the full rationale). */
  .page { width: 100%; max-width: 1040px; margin: 0 auto; min-width: 0; container-type: inline-size; }
  /* The screen's cards 16 px apart in one column, and from an 880 px page in two stacks (DESIGN.md, "Desktop"),
     keyed on the page's own width: what the athlete trains for and their body, then their shoes and injuries, so the
     order down the columns is the phone's. */
  .cols, .col { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  @container (min-width: 880px) {
    .cols { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-5); align-items: start; }
  }
  .card { padding: var(--space-4) var(--space-5) var(--space-5); display: flex; flex-direction: column; }
  .hint { margin: var(--space-3) 0 0; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }

  /* A goal's row, the whole of it the way to its entry: the title and how far off it is on one line, the rest under
     the title, and the chevron at the row's middle. */
  .goals { list-style: none; margin: 0 0 calc(-1 * var(--space-3)); padding: 0; }
  .goals > li { padding: var(--space-1) 0; min-width: 0; }
  .goals > li + li { border-top: 1px solid var(--divider); }
  .goal { display: flex; align-items: center; gap: var(--space-3); min-height: 48px; padding: var(--space-2) 0; color: inherit;
          text-decoration: none; border-radius: var(--r-tag); }
  .goal:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .gbody { flex: 1 1 auto; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: baseline;
           gap: var(--space-1) var(--space-3); }
  .gbody > * { grid-column: 1 / -1; min-width: 0; }
  .gbody > .gtitle { grid-column: 1; font: 600 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .goal:hover .gtitle { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .lead .gbody > .gtitle { font-size: var(--fs-lead); font-weight: 700; }
  .gbody > .left { grid-column: 2; justify-self: end; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  /* The `font` shorthand resets the tabular figures, so they come after it (as FigureBlock's do). */
  .lead .num { font: var(--fw-figure) var(--fs-figure-sm)/1 var(--font-display); font-stretch: var(--display-stretch);
               font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .gwhen { font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); }
  /* The title leads and a figure is bold; the athlete's words are read, not shouted (a target may be a sentence). */
  .gsay { font: 500 var(--fs-ui)/1.45 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .gsay.fig { font-weight: 600; }
  .gsay.for { font-weight: 400; color: var(--ink-1); }
  .lbl { margin-right: var(--space-1); }
  .lbl, .beside { font-weight: 500; font-size: var(--fs-small); color: var(--ink-2); }
  /* A long text says its first lines (a screen reader hears it whole); the goal's entry says it all. */
  .clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .chev { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round;
          stroke-linejoin: round; }

  /* The body's figures: one grid, each row on it (subgrid). A row's second line spans the label's column and the
     value's, ending under the value, so it never widens the value's column and squeezes the label. */
  .table { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(3.5em, max-content); column-gap: var(--space-3); }
  .thead, .stat { grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; align-items: baseline; }
  .thead { margin-bottom: var(--space-1); }
  .table > .thead > :global(.sh) { grid-column: 1; }
  .source { grid-column: 2 / -1; justify-self: end; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .colhead { justify-self: end; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .stat { padding: 10px 0; }
  .stat + .stat { border-top: 1px solid var(--divider); }
  .sl { font: 500 var(--fs-small)/1.35 var(--font-ui); color: var(--ink-2); }
  /* The athlete's figures lead (DESIGN.md, principle 2): the display width, as every key figure, in tabular
     figures, on the same step as a shoe's distance. */
  .sv { justify-self: end; text-align: right; font: 700 var(--fs-num)/1.2 var(--font-display);
        font-stretch: var(--display-stretch); color: var(--ink-0); }
  .unit { font: 500 var(--fs-meta) var(--font-ui); font-stretch: normal; color: var(--ink-2); }
  .ssub { grid-column: 1 / span 2; justify-self: end; margin-top: 2px; text-align: right;
          font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .on { justify-self: end; font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .who { grid-column: 2 / -1; justify-self: end; font: 600 var(--fs-ui)/1.35 var(--font-ui); color: var(--ink-0); text-align: right; }

  /* A quiet inline link into the Zones sub-tab: ink, underlined, as every link on a card. */
  .zoneslink { align-self: flex-start; min-height: 44px; margin: var(--space-1) 0 calc(-1 * var(--space-3));
               padding: 0 var(--space-2) 0 0; background: none; border: none; cursor: pointer;
               font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-0); text-decoration: underline;
               text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .zoneslink:hover { text-decoration-thickness: 2px; }
  .zoneslink:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }

  /* Injuries and illnesses: one grid, each episode a row on it (subgrid), so the onsets and the ends stand
     in two columns named once at the head (D214). A row's type and state, and its note, span the site's
     column, so they never widen a day's. Ended is empty while an episode is open. The title takes its own line and
     the two days' names stand under it, over their columns, so it never wraps between them (the capture of 12-09
     read "Injuries and / illnesses"). */
  .episodes { display: grid; grid-template-columns: minmax(0, 1fr) minmax(3.5em, max-content) minmax(3.5em, max-content);
              column-gap: var(--space-3); }
  .episodes > .thead > :global(.sh) { grid-column: 1 / -1; }
  .episodes > .thead > .colhead { grid-row: 2; margin-top: var(--space-2); }
  .episodes > .thead > .colhead.onset { grid-column: 2; }
  .episodes > .thead > .colhead.ended { grid-column: 3; }
  .injury { grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; align-items: baseline; row-gap: 2px;
            padding: 10px 0; }
  .injury + .injury { border-top: 1px solid var(--divider); }
  .injury:last-child { padding-bottom: 0; }
  .injloc { font: 700 var(--fs-small)/1.35 var(--font-ui); color: var(--ink-0); min-width: 0; overflow-wrap: anywhere; }
  .injury .on { max-width: 9em; white-space: normal; text-align: right; }
  .injmeta { grid-column: 1; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  /* An episode's state is a word, never a chip nor an alarm (DESIGN.md): an active one in ink, one watched in
     the second ink, a resolved one quiet. A resolved episode is quiet by its ink, never by fading (UX-014). */
  .injstatus { font-weight: 600; }
  .injstatus.active { color: var(--ink-0); }
  .injstatus.monitoring { color: var(--ink-1); }
  .injstatus.resolved { color: var(--ink-2); }
  .injury.resolved .injloc { color: var(--ink-1); }
  .injnote { grid-column: 1 / -1; margin: 6px 0 0; font-size: var(--fs-meta); color: var(--ink-2); }
</style>
