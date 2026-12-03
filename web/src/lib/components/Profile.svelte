<script>
  import Notifications from "./Notifications.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import ShoesCard from "./ShoesCard.svelte";
  import { withoutIds } from "../words.js";
  let { profile, shoes = null, onsuggest = null, onzones = null } = $props();

  // Injuries face the live record forward; the builder already ordered them.
  const activeInjuries = $derived((profile?.injuries ?? []).filter((i) => i.status !== "resolved"));
  const resolvedInjuries = $derived((profile?.injuries ?? []).filter((i) => i.status === "resolved"));

  const statusLabel = { monitoring: "Monitoring", active: "Active", resolved: "Resolved" };
</script>

<div class="page">
  {#if !profile}
    <p class="serif empty">Your athlete profile is not set up yet.</p>
  {:else}
    <div class="cols">
      <!-- LEFT: identity, physiology, threshold anchors -->
      <div class="col">
        <div class="card head">
          <div class="avatar">{profile.initials}</div>
          <div class="who">
            <span class="name">{profile.name}</span>
            {#if profile.descriptor}<span class="descriptor">{profile.descriptor}</span>{/if}
          </div>
          <span class="ro" title="Identity, physiology and thresholds are read-only here: they come from your athlete profile and your thresholds">Read-only</span>
        </div>

        {#if profile.bio?.length}
          <div class="card">
            <SectionHeader title="Physiology" />
            <div class="rows">
              {#each profile.bio as s (s.label)}
                <div class="stat">
                  <span class="sl">{s.label}</span>
                  <span class="sv tnum">{s.value}{#if s.sub}<span class="ssub">{` · ${s.sub}`}</span>{/if}</span>
                </div>
              {/each}
            </div>
          </div>
        {/if}

        {#if profile.core_stats?.length}
          <div class="card">
            <SectionHeader title="Thresholds" />
            <div class="rows">
              {#each profile.core_stats as s (s.label)}
                <div class="stat" class:muted={s.stale}>
                  <span class="sl">{s.label}</span>
                  <span class="sv tnum">{s.value}{#if s.sub}<span class="ssub">{` · ${s.sub}`}</span>{/if}</span>
                </div>
              {/each}
            </div>
            <p class="hint serif">Anchors come from the threshold pipeline; a dash means no current test.</p>
            <!-- The zone tables these anchors produce live in their own sub-tab —
                 six of them, which is a page, not a card. -->
            <button class="zoneslink" type="button" onclick={() => onzones?.()}>
              Training zones<span aria-hidden="true">{" →"}</span>
            </button>
          </div>
        {/if}
      </div>

      <!-- RIGHT: injuries -->
      <div class="col">
        <div class="card">
          <SectionHeader title="Injuries" />
          {#if activeInjuries.length === 0 && resolvedInjuries.length === 0}
            <p class="hint serif">No injuries on record.</p>
          {/if}
          {#each activeInjuries as inj (inj.id)}
            <div class="injury well">
              <div class="injhead">
                <span class="injloc">{inj.location}</span>
                <span class="injstatus {inj.status}">{statusLabel[inj.status] ?? inj.status}</span>
              </div>
              <div class="injgrid">
                {#if inj.onset}<div><span class="il">Onset</span><span class="iv">{inj.onset}</span></div>{/if}
                {#if inj.kind}<div class="wide"><span class="il">Type</span><span class="iv">{inj.kind}</span></div>{/if}
              </div>
              {#if inj.note}<p class="injnote serif">{withoutIds(inj.note)}</p>{/if}
            </div>
          {/each}
          {#each resolvedInjuries as inj (inj.id)}
            <div class="injury resolved">
              <div class="injhead">
                <span class="injloc">{inj.location}</span>
                <span class="injstatus resolved">{statusLabel[inj.status] ?? inj.status}</span>
              </div>
              <div class="injgrid">
                {#if inj.onset}<div><span class="il">Onset</span><span class="iv">{inj.onset}</span></div>{/if}
                {#if inj.kind}<div class="wide"><span class="il">Type</span><span class="iv">{inj.kind}</span></div>{/if}
              </div>
              {#if inj.note}<p class="injnote serif">{withoutIds(inj.note)}</p>{/if}
            </div>
          {/each}
        </div>
      </div>
    </div>
  {/if}

  <!-- Always reachable, profile or not: the athlete's running shoes and how far each has run (WP45). -->
  <ShoesCard card={shoes} />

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
  .page { width: 100%; max-width: 1040px; margin: 0 auto; }

  /* Submit-a-suggestion entry — links to the #/profile/suggest sub-page */
  .suggestcard { display: flex; align-items: center; gap: 13px; width: 100%; text-align: left;
                 background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card);
                 padding: 15px 16px; margin-top: 12px; cursor: pointer; }
  .suggestcard:hover { border-color: var(--border-2); background: var(--surface-2); }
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
  .cols { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .col { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .card { padding: 16px; }

  /* header */
  .head { display: flex; align-items: center; gap: 14px; }
  .avatar { width: 46px; height: 46px; flex: 0 0 auto; border-radius: 50%; background: var(--surface-2);
            border: 1px solid var(--border-1); display: grid; place-items: center;
            font: 700 16px var(--font-ui); letter-spacing: 0.04em; color: var(--ink-1); }
  .who { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .name { font: 700 20px var(--font-ui); letter-spacing: -0.01em; color: var(--ink-0); }
  .descriptor { font: 500 13px var(--font-ui); color: var(--ink-2); }
  /* Read-only says a state: a word, never an outlined pill that reads as a button (DESIGN.md). */
  .ro { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); flex: 0 0 auto; }

  /* A card's heading is a module's (SectionHeader), its rows under it. */
  .card > :global(.sh) { margin-bottom: var(--space-3); }

  /* A quiet inline link into the Zones sub-tab: ink, underlined, as every link on a sheet. */
  .zoneslink { display: inline-flex; align-items: center; min-height: 44px; margin-top: var(--space-1); padding: 0 var(--space-2) 0 0;
               background: none; border: none; cursor: pointer;
               font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-0); text-decoration: underline;
               text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .zoneslink:hover { text-decoration-thickness: 2px; }
  .zoneslink:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }

  /* label ↔ value stat rows */
  .rows { display: flex; flex-direction: column; }
  .stat { display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
          padding: 8px 0; border-bottom: 1px solid var(--divider); }
  .stat:last-child { border-bottom: none; }
  .sl { font: 500 13px var(--font-ui); color: var(--ink-2); }
  .sv { font: 700 14px var(--font-ui); color: var(--ink-0); text-align: right; }
  .ssub { font-weight: 500; color: var(--ink-3); }
  .stat.muted .sv { color: var(--ink-3); }
  .hint { margin: 10px 0 0; font-size: 12px; color: var(--ink-3); }

  /* injuries */
  .injury { border-radius: 10px; padding: 12px; margin-top: 10px; }
  .injury:first-of-type { margin-top: 0; }
  .injury.well { background: var(--surface-2); border: 1px solid var(--border-1); }
  /* A resolved injury is quiet by its ink, never by fading (UX-014): its site, values and note in ink-2. */
  .injury.resolved { border-top: 1px solid var(--divider); padding: 12px 2px 2px; }
  .injury.resolved .injloc, .injury.resolved .iv, .injury.resolved .injnote { color: var(--ink-2); }
  .injhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 9px; }
  .injloc { font: 700 14px var(--font-ui); color: var(--ink-0); }
  /* An injury's state is a word at its row's end, never a chip nor an alarm (DESIGN.md): an active
     one in ink, one watched in the second ink, a resolved one quiet. */
  .injstatus { flex: 0 0 auto; font: 600 var(--fs-meta)/1.4 var(--font-ui); white-space: nowrap; }
  .injstatus.active { color: var(--ink-0); }
  .injstatus.monitoring { color: var(--ink-1); }
  .injstatus.resolved { color: var(--ink-2); }
  .injgrid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; }
  .injgrid .wide { grid-column: 1 / -1; }
  .il { display: block; font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); margin-bottom: 2px; }
  .iv { font: 500 12px var(--font-ui); color: var(--ink-1); }
  .injnote { margin: 10px 0 0; font-size: 12px; color: var(--ink-2); }

  @media (min-width: 721px) {
    .cols { display: grid; grid-template-columns: 1.15fr 1fr; align-items: start; }
  }
</style>
