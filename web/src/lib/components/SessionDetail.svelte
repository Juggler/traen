<script>
  // Session (m003 TASK-011; UX-008, UX-004, FEAT-008). One session, in the order the athlete needs
  // it: the session card first (its photo, title, status, key figures and the profile at full
  // size), then how it went once it is done, then its structure with exact amounts, targets and
  // rests, then the explanation (the purpose, why this session), then the actions,
  // the session's one primary action first (UX-008). A strength log's primary sits directly under
  // its sets, and a planned swim's is the report's Send. What the
  // athlete records afterwards (the post-session record, comments) follows, and last the session's
  // changes with their reasons. One column at every width (UX-016), the same in the Week's desktop
  // panel (`embedded`, without its Back).
  import { untrack } from "svelte";
  import BackButton from "./BackButton.svelte";
  import Button from "./Button.svelte";
  import ExecutionSummary from "./ExecutionSummary.svelte";
  import FigureBlock from "./FigureBlock.svelte";
  import Fold from "./Fold.svelte";
  import Parts from "./Parts.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import SessionChanges from "./SessionChanges.svelte";
  import SessionHero from "./SessionHero.svelte";
  import SessionReportCard from "./SessionReportCard.svelte";
  import SessionStructure from "./SessionStructure.svelte";
  import SetTableCompare from "./SetTableCompare.svelte";
  import ShoePick from "./ShoePick.svelte";
  import StatusBadge from "./StatusBadge.svelte";
  import StrengthSetTable from "./StrengthSetTable.svelte";
  import SwimReportComposer from "./SwimReportComposer.svelte";
  import SwimReportTable from "./SwimReportTable.svelte";
  import ZoneCompareBar from "./ZoneCompareBar.svelte";
  import { interactions, toggleCompletion, addComment, loadSessionReport, sessionReports } from "../interactions.svelte.js";
  import { fuellingPlanLabel } from "../sessionReport.js";
  import { openActivity } from "../activityNav.svelte.js";
  import { goTo } from "../routes.js";
  import { photoFor } from "../photos.js";
  import { fmtDate, localToday } from "../dates.js";
  import { completionLocked, isExecuted, strengthCapture } from "../status.js";
  import { asLine, athleteNotes, noteParagraphs, SPORT_LABEL } from "../words.js";
  import { amountOf, keyFigures, mainSet, planDistance, sessionActions, splitAmount, strengthCounts, targetParts } from "../sessionView.js";

  let { session = null, onback, embedded = false } = $props();
  const uid = $props.id();

  let draft = $state("");
  const comments = $derived(session ? interactions.comments[session.id] ?? [] : []);
  // The note leaves the box as it joins the list; a send that fails puts it back as it was typed, to send
  // again, ahead of any note the athlete has begun since. One send at a time (a POST appends).
  let sending = $state(false);
  async function submit() {
    const typed = draft;
    if (!typed.trim() || sending) return;
    sending = true;
    draft = "";
    try {
      if (!(await addComment(session.id, typed))) draft = draft.trim() ? `${typed.trimEnd()}\n${draft}` : typed;
    } finally {
      sending = false;
    }
  }
  // A comment or a tick that did not land says so beside its control (interactions.writeErrors).
  const commentError = $derived(session ? interactions.writeErrors[`comment:${session.id}`] : null);
  const tickError = $derived(session ? interactions.writeErrors[`done:${session.id}`] : null);

  // The completion control (sessionActions) reads the effective done-state (Garmin match, manual
  // row, or optimistic overlay, all folded into session.status). It locks when a Garmin activity
  // already claimed the session: that completion is device-owned, not the athlete's to un-toggle.
  // A manual mark stays an interactive toggle: un-marking deletes the manual activity row.
  const locked = $derived(completionLocked(session));
  // A strength session goes "completed" on its first logged set. While sets are still
  // outstanding, say so rather than claiming a session that isn't finished.
  const capture = $derived(session ? strengthCapture(session) : null);
  const logging = $derived(capture != null && !capture.complete && !locked ? capture : null);
  const kind = $derived(session?.structure?.kind);
  // The strength log's live counts, before any autosave, and the log itself, whose "log the rest
  // as prescribed" is the primary action while sets are left.
  let strengthLive = $state(null);
  let strengthLog = $state(null);
  const actions = $derived(session ? sessionActions(session, kind === "strength" ? strengthLive : null) : null);

  // A confirmed swim report, straight off the snapshot payload. The composer is offered on any swim
  // the device has not already claimed and that is not dated after today (`actions.swim`); a report
  // sent for a session already marked done upgrades it in place.
  const swimReport = $derived(session?.sport === "swim" ? session.swim_report : null);
  // Fetch the record once the session has an activity to attach it to.
  //
  // The key is read tracked (a new activity must fetch); the CALL is untracked.
  // loadSessionReport runs its synchronous prefix inside this effect, and that
  // prefix reads `sessionReports.errors` and then assigns it, so tracked, the
  // effect invalidated itself, re-ran before the GET could resolve, and spun
  // until Svelte's guard threw effect_update_depth_exceeded (1000 GETs deep).
  // A refresh moves the store's epoch, which re-reads the record on screen.
  $effect(() => {
    const activityKey = session?.activity_key;
    void sessionReports.epoch;
    if (activityKey) untrack(() => loadSessionReport(activityKey));
  });

  // The card: the date, sport, part and key first, the plan's code last as a quiet reference.
  const code = $derived(session?.title?.match(/^([A-Z]{0,3}\d{1,3})\s*(?:AM|PM)?\s*[—–-]/u)?.[1] ?? null);
  // The card's date line and small print are parts: a line breaks between them, never inside one
  // ("Key session", "Difficulty 4/10"), and leaves no separator at its end (Parts).
  const eyebrow = $derived(session ? [fmtDate(session.date), SPORT_LABEL[session.sport] ?? "Session", session.part,
                                      session.key ? "Key session" : null, code].filter(Boolean) : []);
  const pool = $derived(session?.pool_length ? `${String(session.pool_length).replace(/(\d)\s*m$/, "$1 m")} pool` : null);
  const details = $derived(session ? [pool, session.difficulty ? `Difficulty ${session.difficulty}/10` : null,
                                      session.rpe_overall ? `${session.rpe_overall} overall` : null].filter(Boolean) : []);
  // The card's figures, true in every state: done figures with the plan as their caption once the
  // session is done, the planned distance when its pace cannot be timed, else the plan (sessionView).
  const figures = $derived(keyFigures(session));
  // What the card already states of the result (its done duration), so "How it went" says it once.
  const stated = $derived(figures.filter((f) => f.done).map((f) => f.metric));
  const executed = $derived(!!session && isExecuted(session.status) && !!session.execution?.executed);
  const main = $derived(kind === "endurance" ? mainSet(session.structure.steps ?? []) : null);
  const mainTarget = $derived(targetParts(main?.target));
  const mainAmount = $derived(splitAmount(main?.amount));
  const mainRest = $derived(main?.rest ? splitAmount(amountOf(main.rest)) : null);
  const restCaption = $derived.by(() => {
    if (!main?.rest) return "";
    // One word, so the three figures keep one row on a phone; the table gives the recovery's target.
    return main.rest.kind === "rest" || main.rest.intent === "rest" ? "Rest" : (main.rest.name || "Recovery");
  });
  const counts = $derived(kind === "strength" ? strengthCounts(session) : null);
  // The month keeps a frosty photo off a summer's session; the card's photo column is tall, so
  // it takes a portrait photo.
  const photo = $derived(session ? photoFor({ key: session.id, sport: session.sport, workoutType: session.workout_type ?? undefined,
                                              month: Number(String(session.date).slice(5, 7)) || undefined,
                                              shape: "tall" }) : null);

  const notes = $derived(noteParagraphs(athleteNotes(session?.description)));
  const purpose = $derived(asLine(session?.purpose));
  // Marking it done by hand: the primary action when the session has no other, else beside it, quiet
  // beside the swim report (the old screen's link) and secondary beside the activity; a line, not a
  // control, once a device recorded the session.
  const toggleLook = $derived(actions?.primary?.kind === "toggle" ? "primary"
    : actions?.primary?.kind === "swim" ? "quiet" : "secondary");
  const lockLine = $derived(!!actions?.toggle?.locked && toggleLook !== "primary");
  const hasStructure = $derived(
    (kind === "endurance" && session.structure.steps?.length > 0) || (kind === "strength" && session.structure.blocks?.length > 0)
  );
  const prep = $derived(!!(session?.fuelling || session?.equipment?.length || session?.export_to_garmin === false));
  const result = $derived(!!session && (isExecuted(session.status) || session.status === "missed"
    || session.marked === true));
  // Pressing the toggle moves it: the result appears above it, and once the activity behind a mark is
  // in, the activity's data takes the primary place above it (an unmark takes both away again). The
  // toggle is one button in one place whatever its look, so it keeps the focus through the move
  // (UX-014): drawn in two places, it was replaced by a new button and the focus fell to the page.
  // While it has the focus it is kept in sight, clear of the bottom navigation (its scroll margin).
  // Only a move scrolls: a refresh that leaves the toggle where it was does not.
  let toggleBox = $state(null);
  $effect(() => {
    void toggleLook;
    void result;
    if (toggleBox?.contains(document.activeElement)) toggleBox.scrollIntoView({ block: "nearest" });
  });
  let whyOpen = $state(false);
</script>

{#snippet heroFigures()}
  {#each figures as f (f.caption)}<FigureBlock value={f.value} unit={f.unit} caption={f.caption} size={f.size} />{/each}
{/snippet}

{#snippet toggleButton(variant)}
  <Button {variant} full={variant !== "quiet"} chevron={false} aria-pressed={actions.toggle.done ? "true" : "false"}
          onclick={() => toggleCompletion(session.id, actions.toggle.done)}>
    {#if variant === "quiet"}
      <!-- The quiet action is underlined text, as a link reads; an icon would break its underline. -->
      {actions.toggle.done ? "Completed" : "Mark completed"}
    {:else}
      <span class="withicon">
        {#if actions.toggle.done}
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path class="tick" d="M7.5 12.5l3 3 6-6.5" /></svg>Completed
        {:else}
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Mark completed
        {/if}
      </span>
    {/if}
  </Button>
{/snippet}

{#snippet logRow()}
  {#if actions?.primary?.kind === "log"}
    <!-- The strength log's primary action, directly under the sets it logs. -->
    <div class="logrow">
      <Button variant="primary" full chevron={false} aria-describedby="{uid}-loghint"
              onclick={() => strengthLog?.logAll()}>{actions.primary.label}</Button>
      <p class="loghint" id="{uid}-loghint">Each set is logged as prescribed. You can change any of them afterwards.</p>
    </div>
  {/if}
{/snippet}

{#snippet about()}
  <!-- The explanation (UX-008): the purpose and why, each when the session has it. -->
  {#if purpose || notes.length}
    <section class="card about" aria-label="About this session">
      {#if purpose}
        <div class="aboutrow">
          <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="4" /><circle cx="12" cy="12" r="0.8" /></svg>
          <div class="ab">
            <h2 class="abh">Purpose</h2>
            <p class="abt">{purpose}</p>
          </div>
        </div>
      {/if}
      {#if notes.length}
        <div class="aboutrow why">
          <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.5c2.5-1 5-1 8 1 3-2 5.5-2 8-1v13c-2.5-1-5-1-8 1-3-2-5.5-2-8-1z" /><path d="M12 6.5v13" /></svg>
          <div class="ab">
            <Fold title open={whyOpen} controls="{uid}-why" ontoggle={() => (whyOpen = !whyOpen)}>Why this session?</Fold>
            <div class="whytext" id="{uid}-why" hidden={!whyOpen}>
              {#each notes as para, i (i)}<p>{para}</p>{/each}
            </div>
          </div>
        </div>
      {/if}
    </section>
  {/if}
{/snippet}

{#snippet status()}
  <StatusBadge status={session.status} {logging} />
{/snippet}

{#snippet mainRow()}
  {#if main}
    <!-- The main set's key figures: how much, at what target, and the rest between its efforts. -->
    <section class="mainset" aria-label="Main set">
      <!-- Once done, the row is the plan the done figures above are read against, not a verdict. -->
      <p class="ms-name"><Parts parts={[main.name, executed ? "planned" : null]} /></p>
      <div class="ms-figs">
        {#if mainAmount}<FigureBlock value={mainAmount.value} unit={mainAmount.unit} caption="Work" size="normal" />{/if}
        {#if mainTarget}<FigureBlock value={mainTarget.value} unit={mainTarget.unit} caption={mainTarget.note} />{/if}
        {#if mainRest}<FigureBlock value={mainRest.value} unit={mainRest.unit} caption={restCaption} size="normal" />{/if}
      </div>
    </section>
  {:else if counts?.exercises}
    <section class="mainset" aria-label="Exercises">
      <div class="ms-figs">
        <FigureBlock value={counts.exercises} caption={counts.exercises === 1 ? "Exercise" : "Exercises"} size="normal" />
        {#if counts.sets}<FigureBlock value={counts.sets} caption={counts.sets === 1 ? "Set" : "Sets"} size="normal" />{/if}
      </div>
    </section>
  {/if}
{/snippet}

<div class="detail">
  {#if !embedded}
    <BackButton {onback} />
  {/if}

  {#if !session}
    <!-- The route names a session the plan no longer holds (a deleted or rewritten week). -->
    <section class="card gone" aria-labelledby="{uid}-gone">
      <h2 class="gone-title" id="{uid}-gone">This session is not in your plan</h2>
      <p class="gone-line">It may have been moved or replaced. Your week shows what is planned now.</p>
      <Button variant="primary" full onclick={() => goTo({ kind: "calendar" })}>Open your week</Button>
    </section>
  {:else}
    <SessionHero {session} {photo} {eyebrow} {details} badge={status} figures={heroFigures}
                 lead={main || counts?.exercises ? mainRow : null} />

    {#if result}
      <!-- What happened, against the plan: the result comes before the explanation (UX-004). -->
      <section class="card" aria-labelledby="{uid}-result">
        <h2 class="h" id="{uid}-result">How it went</h2>
        <ExecutionSummary execution={session.execution} status={session.status} sport={session.sport}
                          marked={session.marked === true} plannedDistance={planDistance(session)} omit={stated} />
        <!-- For swim the as-swum table REPLACES SetTableCompare and absorbs its outcome dots: one
             table answers both "what did you swim?" and "did you do the session?". -->
        {#if swimReport}
          <SwimReportTable report={swimReport} compare={session.execution?.sets ?? []} />
        {:else if session.execution?.sets?.length}
          <SetTableCompare sets={session.execution.sets} />
        {/if}
        {#if session.execution?.zones?.some((z) => z.actual_min != null)}
          <ZoneCompareBar zones={session.execution.zones} />
        {/if}
      </section>
    {/if}

    <!-- A strength log is the session's action: its purpose comes before it (UX-004). -->
    {#if kind === "strength"}{@render about()}{/if}

    <section class="card" aria-labelledby="{uid}-structure">
      <h2 class="h" id="{uid}-structure">{kind === "strength" ? "Exercises" : "Session structure"}</h2>
      {#if session.shoe}
        <!-- A run still to come: its shoe, read before the session with the rest of the kit (WP45). -->
        <div class="shoerow"><ShoePick kind="session" id={session.id} view={session.shoe} /></div>
      {/if}
      {#if prep}
        <!-- What to have ready, read before the session and before the log: fuel, gear, device. -->
        <dl class="prep">
          {#if session.fuelling}
            <!-- The prescribed fuelling dose (gap 12), read BEFORE the session, which is the point of
                 prescribing it. Rates only; the recorded side lives in the record below. -->
            <div><dt>Fuel</dt><dd><span class="tnum">{fuellingPlanLabel(session.fuelling)}</span>{#if session.fuelling.notes}<span class="soft">. {session.fuelling.notes}</span>{/if}</dd></div>
          {/if}
          {#if session.equipment?.length}<div><dt>Gear</dt><dd>{session.equipment.join(", ")}</dd></div>{/if}
          {#if session.export_to_garmin === false}<div><dt>Device</dt><dd>Not sent to your watch</dd></div>{/if}
        </dl>
      {/if}
      {#if kind === "strength"}
        <StrengthSetTable {session} {locked} bind:live={strengthLive} bind:this={strengthLog} after={logRow} />
      {:else if kind === "endurance" && hasStructure}
        <SessionStructure steps={session.structure.steps} main={main?.top ?? null} />
      {:else}
        <p class="plain">{[session.structure.effort, session.structure.activity_type].filter(Boolean).join(" · ")
          || "No steps are written for this session."}</p>
      {/if}
    </section>

    {#if kind !== "strength"}{@render about()}{/if}

    {#if actions}
      <!-- The actions, closing the screen: the session's one primary action, then marking it done by
           hand when that is not the primary. -->
      <div class="actions">
        {#if actions.primary?.kind === "swim"}
          <section class="card" aria-label="Log what you swam"><SwimReportComposer {session} primary /></section>
        {:else if actions.primary?.kind === "activity"}
          <Button variant="primary" full onclick={() => openActivity(session.activity_key)}>View activity data</Button>
        {/if}
        {#if actions.activity && actions.primary?.kind !== "activity"}
          <Button variant="secondary" full onclick={() => openActivity(session.activity_key)}>View activity data</Button>
        {/if}
        {#if lockLine}
          <p class="lockline">
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M7.5 12.5l3 3 6-6.5" /></svg>
            Your watch recorded this session, so it stays completed.
          </p>
        {:else if actions.toggle}
          <!-- One toggle in one place, whatever its look: the primary action, nothing above it; beside
               the swim report the old screen's quiet link; beside the activity a secondary control, so
               a manual mark can be taken back. A mark or an unmark changes its look and what stands
               above it, never the button, so the focus stays on it. -->
          <div class="toggle" class:quietrow={toggleLook === "quiet"} bind:this={toggleBox}>
            {#if toggleLook === "quiet"}<span class="or">Or, without the sets:</span>{/if}
            {@render toggleButton(toggleLook)}
            {#if tickError}<p class="writeerror" role="alert">{tickError}</p>{/if}
          </div>
        {/if}
      </div>
    {/if}

    {#if actions?.swim && actions.primary?.kind !== "swim"}
      <!-- A swim already marked done by hand: its report upgrades the mark in place. -->
      <section class="card" aria-label="Log what you swam"><SwimReportComposer {session} /></section>
    {/if}

    <!-- The post-session record, on every sport but strength, whose log collects the same three
         fields beside its sets. Offered once the session has an activity behind it, and attached
         to the activity, the handle that survives a retransform. Keyed: the card holds
         per-activity draft, hydration and save-queue state that must never carry over. -->
    {#if session.activity_key && kind !== "strength"}
      {#key session.activity_key}
        <section class="card">
          <SessionReportCard
            activityKey={session.activity_key}
            durationMinutes={session.execution?.duration_min ?? session.duration_min ?? 0}
            plannedFuelling={session.fuelling ?? null}
          />
        </section>
      {/key}
    {/if}

    <section class="card comments" aria-label="Comments">
      <SectionHeader title="Comments" />
      {#each comments as c (c.id)}
        <div class="comment">
          <p class="cbody">{c.body}</p>
          <span class="cmeta">{fmtDate(localToday(new Date(c.created_at)))}</span>
        </div>
      {/each}
      <label class="clabel" for="comment-{session.id}">Add a note about this session</label>
      <div class="cadd">
        <textarea class="cinput" id="comment-{session.id}" name="comment" bind:value={draft} rows="2"></textarea>
        <Button variant="secondary" disabled={!draft.trim()} busy={sending} reason="Write a note first."
                onclick={submit}>Add</Button>
      </div>
      {#if commentError}<p class="writeerror" role="alert">{commentError}</p>{/if}
    </section>

    <!-- Last, and quiet: how the session came to be as it is, with each change's reason. -->
    <SessionChanges changes={session.changes ?? []} />
  {/if}
</div>

<style>
  /* One column at every width (UX-016), centred beside the side navigation on a wide screen. */
  .detail { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-4);
            min-width: 0; overflow-x: clip; }

  .card { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5) var(--space-5); }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }

  /* The main set inside the session card: its name, then its key figures in a row. */
  .mainset { display: flex; flex-direction: column; gap: var(--space-2); padding-top: var(--space-3);
             border-top: 1px solid var(--divider); }
  .ms-name { margin: 0; font: 600 var(--fs-small) var(--font-ui); color: var(--ink-2); }
  .ms-figs { display: flex; flex-wrap: wrap; align-items: flex-end; column-gap: var(--space-5); row-gap: var(--space-3); }

  .plain { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }
  .shoerow { border-top: 1px solid var(--divider); padding-top: var(--space-3); }
  .prep { margin: 0; display: flex; flex-direction: column; border-top: 1px solid var(--divider); padding-top: var(--space-2); }
  .prep > div { display: grid; grid-template-columns: 64px minmax(0, 1fr); gap: var(--space-3); padding: var(--space-1) 0; }
  .prep dt { font: 600 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .prep dd { margin: 0; font: 500 var(--fs-ui)/1.45 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .soft { font-weight: 400; color: var(--ink-1); }

  /* Purpose and why: each a row with its mark, as quiet as text can be and still read. */
  .about { gap: 0; padding-top: var(--space-2); padding-bottom: var(--space-2); }
  .aboutrow { display: grid; grid-template-columns: 24px minmax(0, 1fr); column-gap: var(--space-3); padding: var(--space-3) 0; }
  .aboutrow + .aboutrow { border-top: 1px solid var(--divider); }
  .ic { width: 22px; height: 22px; margin-top: 1px; fill: none; stroke: var(--ink-2); stroke-width: 1.6; stroke-linejoin: round; }
  .ab { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .abh { margin: 0; font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .abt { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .why { padding: var(--space-1) 0; }
  .why .ic { margin-top: 11px; }
  .whytext { display: flex; flex-direction: column; gap: var(--space-2); padding-bottom: var(--space-2);
             font: 400 var(--fs-body)/1.55 var(--font-ui); color: var(--ink-1); white-space: pre-line; overflow-wrap: anywhere; }
  .whytext p { margin: 0; }
  .whytext[hidden] { display: none; }

  /* The actions: the session's one primary action, then marking it done by hand. */
  .actions { display: flex; flex-direction: column; gap: var(--space-3); }
  .toggle { display: flex; flex-direction: column; }
  .logrow { display: flex; flex-direction: column; gap: var(--space-2); }
  .loghint { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); text-align: center; }
  .quietrow { display: flex; flex-direction: row; flex-wrap: wrap; align-items: center; justify-content: center; column-gap: var(--space-1); }
  .or { font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-2); }
  .lockline { margin: 0; display: flex; align-items: center; gap: var(--space-2); min-height: 44px; padding: 0 var(--space-2);
              font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .lockline svg { width: 20px; height: 20px; flex: 0 0 auto; fill: none; stroke: var(--done-ink); stroke-width: 1.8;
                  stroke-linecap: round; stroke-linejoin: round; }
  /* A write that did not land: quiet, beside its control, as the strength log's save error. */
  .writeerror { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .toggle .writeerror { margin-top: var(--space-2); text-align: center; }
  .quietrow .writeerror { flex-basis: 100%; }
  .withicon { display: inline-flex; align-items: center; gap: var(--space-2); }
  .withicon svg { width: 22px; height: 22px; flex: 0 0 auto; fill: none; stroke: currentColor; stroke-width: 1.8;
                  stroke-linecap: round; stroke-linejoin: round; }

  .comments { gap: var(--space-2); }
  .comment { padding: var(--space-2) 0; border-bottom: 1px solid var(--divider); }
  .cbody { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); white-space: pre-wrap; overflow-wrap: anywhere; }
  .cmeta { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .clabel { margin-top: var(--space-1); font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .cadd { display: flex; gap: var(--space-2); align-items: flex-start; }
  .cinput { flex: 1; min-width: 0; min-height: 48px; resize: vertical; padding: var(--space-2) var(--space-3);
            background: var(--surface); border: 1px solid var(--border-control); border-radius: var(--r-input);
            font: 400 var(--fs-body)/1.45 var(--font-ui); color: var(--ink-0); }
  .cinput:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }

  .gone { gap: var(--space-3); }
  .gone-title { margin: 0; font: 700 var(--fs-title)/1.1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  .gone-line { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
