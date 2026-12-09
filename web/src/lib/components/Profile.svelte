<script>
  import GarminCard from "./GarminCard.svelte";
  import Notifications from "./Notifications.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import ShoesCard from "./ShoesCard.svelte";
  import { fullDate, localToday, shortDate } from "../dates.js";
  import { capitalised, withoutIds } from "../words.js";
  let { profile, shoes = null, onsuggest = null, onzones = null } = $props();
  const uid = $props.id();

  // Injuries and illnesses face the live record forward: the builder ordered them active, monitored, then
  // resolved.
  const episodes = $derived(profile?.injuries ?? []);

  const statusLabel = { monitoring: "Monitoring", active: "Active", resolved: "Resolved" };
  const kindLabel = { injury: "Injury", illness: "Illness" };

  // A row's day in the athlete's own form, as every screen writes a date: "1 Jul" this year, "12 Mar 2025"
  // before it (it read "declared 2026-07-01" on each of five rows; the redesign's round 25).
  const thisYear = localToday().slice(0, 4);
  const day = (iso) => (iso.startsWith(thisYear) ? shortDate(iso) : fullDate(iso));
  // The day column is the sheet's: when any section has a day, every section keeps the column, so all the
  // figures end at one right edge (the critic's second look: "70 kg" ended 54 px right of "250 W").
  const anyDay = $derived([...(profile?.bio ?? []), ...(profile?.core_stats ?? [])].some((s) => s.on));
  // A figure's unit in the smaller second ink, as a shoe's "km" (DESIGN.md, principle 2). Only the units the
  // builder prints are split off; any other value ("Male", "193 run · 187 bike") stays whole.
  const UNIT = /^([\d.:]+) (W|kg|cm|bpm|ms|\/km|\/100 m)$/;
  const figure = (value) => UNIT.exec(value)?.slice(1) ?? [value, null];
  // An episode's onset or end as stored: a day in the screens' form, or the athlete's own words.
  const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
  const episodeDay = (value) => (!value ? "" : ISO_DAY.test(value) ? day(value) : capitalised(value));
</script>

<!-- A section's figures as one table: the label, the value and, when any row has one, the day it holds
     from in a column of its own, named once at its head ("Declared", "Since") rather than on every row
     (DESIGN.md: spec rows; Tufte's label once). A second figure, or what is wrong with the value, is a line
     under it. -->
{#snippet figures(id, title, rows, dayword)}
  <div class="table" class:dated={anyDay}>
    <div class="thead">
      <SectionHeader {title} {id} />
      {#if rows.some((s) => s.on)}<span class="colhead">{dayword}</span>{/if}
    </div>
    {#each rows as s (s.label)}
      {@const [num, unit] = figure(s.value)}
      <div class="stat" class:muted={s.stale}>
        <span class="sl">{s.label}</span>
        <span class="sv tnum">{num}{#if unit}<span class="unit">{` ${unit}`}</span>{/if}</span>
        {#if anyDay}<span class="on tnum">{s.on ? day(s.on) : ""}</span>{/if}
        {#if s.sub}<span class="ssub">{s.sub}</span>{/if}
      </div>
    {/each}
  </div>
{/snippet}

<!-- An injury or illness: its site, its onset and its end (the last day with symptoms, D220) in the two
     columns named once at the section's head (D214), its type and state in words under the site, and
     what Claude last wrote of it. -->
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
  {#if !profile}
    <p class="serif empty">Your athlete profile is not set up yet.</p>
  {:else}
    <!-- The athlete is one object, so one sheet (DESIGN.md, principle 1): who they are, then their body,
         their thresholds and their injuries and illnesses as its sections, divided by inset hairlines. Nothing on it is
         edited here, and no word says so: the absence of a control does. -->
    <article class="sheet athlete" aria-labelledby="{uid}-name">
      <header class="head">
        <div class="avatar" aria-hidden="true">{profile.initials}</div>
        <div class="who">
          <span class="name" id="{uid}-name">{profile.name}</span>
          {#if profile.descriptor}<span class="descriptor">{profile.descriptor}</span>{/if}
        </div>
      </header>

      {#if profile.bio?.length}
        <section class="part bio" aria-labelledby="{uid}-bio">
          {@render figures(`${uid}-bio`, "Physiology", profile.bio, "Declared")}
        </section>
      {/if}

      {#if profile.core_stats?.length}
        <section class="part thr" aria-labelledby="{uid}-thr">
          {@render figures(`${uid}-thr`, "Thresholds", profile.core_stats, "Since")}
          <!-- The zone tables these anchors produce live in their own sub-tab: six of them, a page. -->
          <button class="zoneslink" type="button" onclick={() => onzones?.()}>
            Training zones<span aria-hidden="true">{" →"}</span>
          </button>
        </section>
      {/if}

      <section class="part inj" aria-labelledby="{uid}-inj">
        <div class="episodes">
          <div class="thead">
            <SectionHeader title="Injuries and illnesses" id="{uid}-inj" />
            {#if episodes.length}<span class="colhead onset">Onset</span><span class="colhead ended">Ended</span>{/if}
          </div>
          {#if episodes.length === 0}
            <p class="hint">No injuries or illnesses on record.</p>
          {/if}
          {#each episodes as inj (inj.id)}{@render episode(inj)}{/each}
        </div>
      </section>
    </article>
  {/if}

  <!-- Always reachable, profile or not: the athlete's running shoes and how far each has run (WP45). -->
  <ShoesCard card={shoes} />

  <!-- Always reachable, profile or not: the route traen syncs Garmin through, and the athlete's Garmin key,
       pasted here once a year. -->
  <GarminCard />

  <!-- Always reachable, profile or not: this phone's push notifications, for a check-in Claude
       adds and a change to the training plan. -->
  <Notifications />

  <!-- Always reachable, profile or not: the athlete's line to the people building the app. -->
  <button class="suggestcard" type="button" onclick={() => onsuggest?.()} aria-label="Submit a suggestion">
    <span class="scicon" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
      </svg>
    </span>
    <span class="sctext">
      <span class="sctitle">Submit a suggestion</span>
      <span class="scsub">Report a bug or suggest an improvement</span>
    </span>
    <svg class="scarrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  </button>
</div>

<style>
  .empty { padding: 40px; max-width: 44ch; }
  /* width: 100% pins this flex-item page root to its container; an auto cross-margin
     otherwise fit-content-sizes it and a wide descendant overflows the viewport on
     WebKit (see Today.svelte .page for the full rationale). */
  /* The screen's cards 16 px apart (DESIGN.md, space). */
  .page { width: 100%; max-width: 1040px; margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-4); }

  /* Submit-a-suggestion entry — links to the #/profile/suggest sub-page */
  /* A card like every other: the card's shadow, never a line around it (app.css, `.card`). */
  .suggestcard { display: flex; align-items: center; gap: 13px; width: 100%; text-align: left;
                 background: var(--surface); border: none; border-radius: var(--r-card); box-shadow: var(--shadow-card);
                 padding: var(--space-4) var(--space-5); cursor: pointer; }
  .suggestcard:hover { background: var(--surface-2); }
  .suggestcard:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* Orange marks the screen's one action (DESIGN.md): the suggestion's icon and arrow are ink. */
  .scicon { width: 34px; height: 34px; flex: 0 0 auto; border-radius: 9px; display: grid; place-items: center;
            background: var(--surface-2); color: var(--ink-1); }
  .scicon svg { width: 18px; height: 18px; }
  .sctext { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .sctitle { font: 700 14px var(--font-ui); color: var(--ink-0); }
  .scsub { font: 500 12px var(--font-ui); color: var(--ink-2); }
  /* A row that opens a page ends in a chevron, as Plan's weeks do. */
  .scarrow { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2;
             stroke-linecap: round; stroke-linejoin: round; }
  .suggestcard:hover .scarrow { stroke: var(--ink-1); }
  /* The athlete's sheet: its parts padded as a sheet's sections are (ActivityDetail's), the global `.sheet`
     drawing the hairline inset by that padding above each. */
  .head { display: flex; align-items: center; gap: 14px; padding: var(--space-5); }
  /* As much room under a hairline as over it (the critic measured 38 px over, 19 under). The thresholds end in
     the zones link, whose 44 px target holds its own room under it. */
  .part { display: flex; flex-direction: column; padding: var(--space-5); min-width: 0; }
  .part.thr { padding-bottom: var(--space-3); }
  .avatar { width: 46px; height: 46px; flex: 0 0 auto; border-radius: 50%; background: var(--surface-2);
            display: grid; place-items: center; font: 700 16px var(--font-ui); letter-spacing: 0.04em; color: var(--ink-1); }
  .who { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  /* The sheet's title, as a session card's: the display width at the title size, over its section headings. */
  .name { font: 800 var(--fs-title)/1.1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  .descriptor { font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }

  /* A section's figures: one grid, each row on it (subgrid), so the values stand in one column and the days
     in another down the section. A row's second line spans the label's column and the value's, ending under
     the value, so it never widens the value's column and squeezes the label (it wrapped "Threshold pace"). */
  .table { display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: var(--space-3); }
  .table.dated { grid-template-columns: minmax(0, 1fr) auto minmax(3.5em, max-content); }
  .thead, .stat { grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; align-items: baseline; }
  .thead { margin-bottom: var(--space-1); }
  .thead > :global(.sh) { grid-column: 1 / span 2; }
  .colhead { grid-column: 3; justify-self: end; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .stat { padding: 10px 0; }
  .stat:last-child { padding-bottom: 0; }
  .stat + .stat { border-top: 1px solid var(--divider); }
  .sl { font: 500 var(--fs-small)/1.35 var(--font-ui); color: var(--ink-2); }
  /* The athlete's figures lead (DESIGN.md, principle 2): the display width, as every key figure, in tabular
     figures, a size step under a shoe's distance no more (it outranked them at 36 px against 15). */
  .sv { justify-self: end; text-align: right; font: 700 var(--fs-num)/1.2 var(--font-display);
        font-stretch: var(--display-stretch); color: var(--ink-0); }
  .ssub { grid-column: 1 / span 2; justify-self: end; margin-top: 2px; text-align: right;
          font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .on { justify-self: end; font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  /* A threshold past its age band, or one not tested: quiet by its ink, never faded (UX-014). */
  .unit { font: 500 var(--fs-meta) var(--font-ui); font-stretch: normal; color: var(--ink-2); }
  .stat.muted .sv { font: 500 var(--fs-small)/1.35 var(--font-ui); color: var(--ink-2); }

  /* A quiet inline link into the Zones sub-tab: ink, underlined, as every link on a sheet. */
  .zoneslink { display: inline-flex; align-items: center; align-self: flex-start; min-height: 44px; margin-top: var(--space-2);
               padding: 0 var(--space-2) 0 0; background: none; border: none; cursor: pointer;
               font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-0); text-decoration: underline;
               text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .zoneslink:hover { text-decoration-thickness: 2px; }
  .zoneslink:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }

  .part > :global(.sh) { margin-bottom: var(--space-3); }
  .hint { margin: 0; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }

  /* Injuries and illnesses: one grid, each episode a row on it (subgrid), so the onsets and the ends stand
     in two columns named once at the head (D214). A row's type and state, and its note, span the site's
     column, so they never widen a day's. Ended is empty while an episode is open. */
  .episodes { display: grid; grid-template-columns: minmax(0, 1fr) minmax(3.5em, max-content) minmax(3.5em, max-content);
              column-gap: var(--space-3); }
  .episodes > .thead { grid-template-columns: subgrid; }
  .episodes > .thead > :global(.sh) { grid-column: 1; }
  .episodes > .thead > .colhead.onset { grid-column: 2; }
  .episodes > .thead > .colhead.ended { grid-column: 3; }
  .episodes > .hint { grid-column: 1 / -1; }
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

  /* A phone: the section's title takes its own line and the two days' names stand under it, over their
     columns, so the title never wraps between them (the capture of 12-09 read "Injuries and / illnesses"). */
  @media (max-width: 720px) {
    .episodes > .thead > :global(.sh) { grid-column: 1 / -1; }
    .episodes > .thead > .colhead { grid-row: 2; margin-top: var(--space-2); }
  }

  /* Wide: the body and the thresholds on the left, the injuries and illnesses beside them, under the athlete's name. */
  @media (min-width: 721px) {
    .athlete { display: grid; grid-template-columns: 1.15fr 1fr; grid-template-areas: "head head" "bio inj" "thr inj";
               grid-template-rows: auto auto 1fr; align-items: start; }
    .head { grid-area: head; }
    .bio { grid-area: bio; }
    .thr { grid-area: thr; }
    .inj { grid-area: inj; }
  }
</style>
