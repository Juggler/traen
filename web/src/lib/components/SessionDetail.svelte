<script>
  // Session (m003 TASK-011; UX-008, UX-004, FEAT-008). One session, in the order the athlete needs it.
  //
  // **To do**, the session card (its photo, title, key figures and the profile at full size) heads one
  // sheet: the action, the structure and the kit to have ready, the explanation, and last the notes and
  // the session's changes, a row each (UI review 2026-12-02).
  //
  // **Done**, the recording is the screen: the card says what was done, and "How it went" draws it against
  // the plan (Recording), with nothing to open first. The recording was a second screen behind "View
  // activity data", which repeated the card, the result and the record, and hid the rest in seven tabs.
  // What the athlete adds afterwards follows, then every other figure, then the plan. A strength session
  // keeps its log as the middle of the screen, done or not.
  //
  // One column up to a desktop (UX-016), where a session to do holds its card in view on the left, and a
  // done one gives the recording the wide side and stands the record and the plan under the card
  // (DESIGN.md, "Desktop"). The layout keys on the page's own width, so in the Calendar's side sheet
  // (`embedded`, without its Back) it stays one column.
  import { flushSync, untrack } from "svelte";
  import Button from "./Button.svelte";
  import DetailColumns from "./DetailColumns.svelte";
  import ExecutionSummary from "./ExecutionSummary.svelte";
  import FigureBlock from "./FigureBlock.svelte";
  import IntensityProfile from "./IntensityProfile.svelte";
  import Fold from "./Fold.svelte";
  import Recording, { recordingShows } from "./activity/Recording.svelte";
  import RecordingMore from "./activity/RecordingMore.svelte";
  import Parts from "./Parts.svelte";
  import SessionAssessment from "./SessionAssessment.svelte";
  import SessionChanges from "./SessionChanges.svelte";
  import SessionHero from "./SessionHero.svelte";
  import SessionReportCard from "./SessionReportCard.svelte";
  import SessionStructure from "./SessionStructure.svelte";
  import ShoePick from "./ShoePick.svelte";
  import StatusBadge from "./StatusBadge.svelte";
  import StrengthLive from "./StrengthLive.svelte";
  import StrengthSetTable from "./StrengthSetTable.svelte";
  import SwimReportComposer from "./SwimReportComposer.svelte";
  import { interactions, toggleCompletion, addComment, loadSessionReport, sessionReports } from "../interactions.svelte.js";
  import { fuellingPlanLabel } from "../sessionReport.js";
  import { mainSegment, repeatsTheStep } from "../intensityProfile.js";
  import { goTo } from "../routes.js";
  import { planKey } from "../strength.js";
  import { photoFor } from "../photos.js";
  import { fmtDate, localToday } from "../dates.js";
  import { sessionNav } from "../sessionNav.svelte.js";
  import { completionLocked, isExecuted } from "../status.js";
  import { doneFigures, doneWhen, doneWhere, plannedLine, showsRecording } from "../recordingView.js";
  import { asLine, athleteNotes, noteParagraphs, SPORT_LABEL } from "../words.js";
  import { amountOf, keyFigures, mainSet, planDistance, sessionActions, splitAmount, strengthCounts, targetParts } from "../sessionView.js";

  let { session = null, embedded = false, oncloselog = () => {}, refreshVersion = 0 } = $props();
  const uid = $props.id();

  // The athlete's note: its box opens from the record card's row, and takes the focus as it opens.
  let draft = $state("");
  let noteOpen = $state(false);
  let noteBox = $state(null);
  let askedForNote = $state(false); // Add pressed with the box empty
  const comments = $derived(session ? interactions.comments[session.id] ?? [] : []);
  /** The notes the server holds: one still on its way is drawn already, and a read now would miss it. */
  const savedNotes = $derived(comments.filter((c) => !String(c.id).startsWith("tmp-")).length);
  function openNote() {
    noteOpen = !noteOpen;
    if (noteOpen) { flushSync(); noteBox?.focus(); }
  }
  // The note leaves the box as it joins the list; a send that fails puts it back as it was typed, to send
  // again, ahead of any note the athlete has begun since. One send at a time (a POST appends).
  let sending = $state(false);
  async function submit() {
    const typed = draft;
    // Add is never drawn disabled (DESIGN.md, "Disabled buttons"): pressed with the box empty, it says
    // what it needs and puts the cursor there.
    if (!typed.trim()) { askedForNote = true; noteBox?.focus(); return; }
    if (sending) return;
    sending = true;
    draft = "";
    try {
      if (!(await addComment(session.id, typed))) {
        draft = draft.trim() ? `${typed.trimEnd()}\n${draft}` : typed;
        noteOpen = true;
      }
    } finally {
      sending = false;
    }
  }
  // The box stands on a session with no record of its own, and past that while a note in it is not sent:
  // the watch's recording can arrive while the athlete writes, or as a send fails.
  const noting = $derived(!recorded || sending || !!draft.trim());
  // A comment or a tick that did not land says so beside its control (interactions.writeErrors).
  const commentError = $derived(session ? interactions.writeErrors[`comment:${session.id}`] : null);
  const tickError = $derived(session ? interactions.writeErrors[`done:${session.id}`] : null);

  // The recording behind a done session, on the page with it. `spread`: the done screen's own order, on
  // every sport but strength.
  const recording = $derived(session && isExecuted(session.status) ? session.recording ?? null : null);
  const spread = $derived(showsRecording(session));
  // A row the athlete logged by hand holds no recording to draw: the comparison says so in words.
  const byHand = $derived(!!session?.execution?.no_device_data && !session?.swim_report);

  // The completion control (sessionActions) reads the effective done-state (Garmin match, manual
  // row, or optimistic overlay, all folded into session.status). It locks when a Garmin activity
  // already claimed the session: that completion is device-owned, not the athlete's to un-toggle.
  // A manual mark stays an interactive toggle: un-marking deletes the manual activity row.
  const locked = $derived(completionLocked(session));
  const kind = $derived(session?.structure?.kind);
  // The strength log (StrengthLog), which its exercise list makes: what it holds before any autosave.
  let strengthLog = $state.raw(null);
  const actions = $derived(session ? sessionActions(session, strengthLog?.stage ?? null) : null);
  // A strength session goes "completed" on its first logged set. While it is under way, say so rather than claiming a
  // session that isn't finished.
  const logging = $derived(actions?.primary?.kind === "resume" ? strengthLog.progress.required : null);
  // The log one set at a time, over the screen; the week's side panel opens it on the session's own page.
  const live = $derived(!embedded && sessionNav.log && !!strengthLog && !locked && !!actions && session.status !== "planned");
  function openLog({ start = false } = {}) {
    if (start) void strengthLog.startClock();
    goTo({ kind: "session", id: session.id, log: true });
  }
  let sets = $state(null);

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
  const eyebrow = $derived(session ? [recording ? doneWhen(recording) : fmtDate(session.date), SPORT_LABEL[session.sport] ?? "Session", session.part,
                                      session.key ? "Key session" : null, code].filter(Boolean) : []);
  const pool = $derived(session?.pool_length ? `${String(session.pool_length).replace(/(\d)\s*m$/, "$1 m")} pool` : null);
  const asked = $derived(session ? [session.difficulty ? `Difficulty ${session.difficulty}/10` : null,
                                    session.rpe_overall ? `${session.rpe_overall} overall` : null].filter(Boolean) : []);
  // Done, the small print is where and in what weather; what the plan asked for stands with the plan.
  const details = $derived([pool, ...(recording ? doneWhere(recording) : asked)].filter(Boolean));
  // The card's figures, true in every state: done figures with the plan as their caption once the
  // session is done, the planned distance when its pace cannot be timed, else the plan (sessionView).
  const figures = $derived(recording ? doneFigures(recording) : keyFigures(session));
  const planned = $derived(recording ? plannedLine(session) : null);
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
  // Marking it done by hand: the primary action when the session has no other, else a secondary
  // control beside it (beside the swim report, in its card); nothing once a device recorded the session,
  // whose card already says Done (a line saying it stays completed said it a second time, the design
  // critic of 2026-12-02).
  // What a pressed toggle says: one done in part said "Completed" under its card's own "Partial".
  const doneWords = $derived(session?.status === "partial" ? "Logged in part" : "Completed");
  const toggleLook = $derived(actions?.primary?.kind === "toggle" ? "primary" : "secondary");
  // The toggle's own row; a swim's finishing is its own card, toggle and all.
  const actionRow = $derived(!!actions && !actions.swim && !!actions.toggle && !actions.toggle.locked);
  // A swim done with its sets logged: what was swum leads, and writing it again waits in a fold under it.
  // Read on a real swim: the empty box stood over the result. A reading under way opens the fold and leaves
  // it open when it is cancelled or fails, over the words it hands back; the sets it logs shut it.
  const filed = $derived(spread && !!session.swim_report);
  const logged = $derived(session?.swim_report?.text ?? null);
  let rewriting = $state(false);
  const rewritingOpen = $derived(!filed || rewriting);
  $effect(() => { void logged; rewriting = false; });
  $effect(() => { if (interactions.swimJobs[session?.id]) rewriting = true; });
  const hasStructure = $derived(
    (kind === "endurance" && session.structure.steps?.length > 0) || (kind === "strength" && session.structure.blocks?.length > 0)
  );
  // No row for the plan's "not sent to your watch" flag: traen sends no session to a watch, so the line
  // said something of no session, and on a ride or a swim it was the Kit's one row (the audit of 12-03).
  const prep = $derived(!!(session?.fuelling || session?.equipment?.length));
  const result = $derived(!!session && (isExecuted(session.status) || session.status === "missed"
    || session.marked === true));
  // Pressing the toggle changes what stands around it: the result appears under it, a swim's Send
  // steps down from the primary, and once the activity behind a mark is in, its data appears under
  // the result. The toggle is one button in one place whatever its look, so it keeps the focus through the
  // change (UX-014), and the page keeps it where it was pressed: measured before the screen changes
  // and after, the difference is scrolled away, so nothing new lands under the thumb (UI review
  // 2026-12-02), in a browser that does not anchor its scroll as in one that does (a scroll by a
  // script ends that browser's own anchoring). It holds while the toggle has the focus and for a
  // while after a press, since a tap on a phone does not always focus a button.
  let toggleBox = $state(null);
  let pressedAt = 0;
  let keepAt = null;
  const moves = () => [result, toggleLook, actions?.primary?.kind, session?.status, session?.execution,
    session?.activity_key, recording, tickError];
  const holding = () => !!toggleBox && (toggleBox.contains(document.activeElement) || performance.now() - pressedAt < 15000);
  $effect.pre(() => {
    moves();
    keepAt = untrack(holding) ? untrack(() => toggleBox).getBoundingClientRect().top : null;
  });
  $effect(() => {
    moves();
    const box = untrack(() => toggleBox);
    if (keepAt == null || !box) return;
    const moved = box.getBoundingClientRect().top - keepAt;
    keepAt = null;
    if (Math.abs(moved) >= 1) scrollerOf(box).scrollBy(0, moved);
  });
  /** What scrolls the screen: the document on a phone, the shell's content (or the week's panel) wider. */
  function scrollerOf(el) {
    for (let p = el.parentElement; p; p = p.parentElement) {
      const y = getComputedStyle(p).overflowY;
      if ((y === "auto" || y === "scroll") && p.scrollHeight > p.clientHeight) return p;
    }
    return window;
  }
  function toggle() {
    pressedAt = performance.now();
    toggleCompletion(session.id, actions.toggle.done);
  }
  // "How it went" in words, where there is no recording to draw or the athlete logged it themselves, and
  // the recording, where it holds more than the card says of it.
  const told = $derived(result && (!recording || byHand || !!session.execution?.strength));
  const drawn = $derived(!!recording && recordingShows(recording, session));
  /** Whether the post-session record is on the screen. */
  const recorded = $derived(!!session?.activity_key && kind !== "strength");
  const threshold = $derived.by(() => {
    const target = mainSegment(session?.structure?.steps)?.target;
    return target && !target.is_relative ? target.threshold : null;
  });
  let whyOpen = $state(false);
</script>

{#snippet heroFigures()}
  {#each figures as f (f.caption)}<FigureBlock value={f.value} unit={f.unit} caption={f.caption} size={recording ? "normal" : f.size} />{/each}
{/snippet}

{#snippet plannedRow()}
  <!-- What the figures above are read against, in one line (they were a table of dashes and repeats). -->
  <p class="planned">{planned}</p>
{/snippet}

{#snippet toggleButton(variant, full)}
  <Button {variant} {full} chevron={false} aria-pressed={actions.toggle.done ? "true" : "false"}
          data-state={session.status} onclick={toggle}>
    <span class="withicon">
      {#if actions.toggle.done}
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path class="tick" d="M7.5 12.5l3 3 6-6.5" /></svg>{doneWords}
      {:else}
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Mark completed
      {/if}
    </span>
  </Button>
{/snippet}

{#snippet structure()}
  <section class="card" aria-labelledby="{uid}-structure" bind:this={sets}>
    <h2 class="h" id="{uid}-structure">{kind === "strength" ? "Exercises" : "Session structure"}</h2>
    {#if spread}
      <!-- The plan as it was drawn before the session: how hard it was meant to be, and its profile. -->
      {#if asked.length}<p class="asked"><Parts parts={asked} /></p>{/if}
      {#if kind === "endurance" && hasStructure && !repeatsTheStep(session.structure.steps)}
        <IntensityProfile steps={session.structure.steps} sport={session.sport} named={false} stated={null} threshold={threshold} />
      {/if}
    {/if}
    <div class="steps">
      {#if kind === "strength"}
        <!-- A plan changed under an open log is another log: the old one's sets are kept where they still fit. -->
        {#key planKey(session)}<StrengthSetTable {session} {locked} bulk={actions?.primary?.kind === "log"} bind:log={strengthLog} />{/key}
      {:else if kind === "endurance" && hasStructure}
        <SessionStructure steps={session.structure.steps} main={main?.top ?? null} />
      {:else}
        <p class="plain">{[session.structure.effort, session.structure.activity_type].filter(Boolean).join(" · ")
          || "No steps are written for this session."}</p>
      {/if}
    </div>
  </section>
{/snippet}

{#snippet kit()}
  {#if session.shoe || recording?.shoe || prep}
    <!-- The kit, after the work it serves: the run's shoe (the one it was run in, once done), then fuel and
         gear, a row each in one label column, read before the session and before the log. -->
    <section class="card" aria-labelledby="{uid}-kit">
      <h2 class="h" id="{uid}-kit">Kit</h2>
      <div class="kit">
        {#if recording?.shoe}
          <div class="kitshoe"><ShoePick kind="activity" id={recording.shoe.activity_key} view={recording.shoe} /></div>
        {:else if session.shoe}
          <div class="kitshoe"><ShoePick kind="session" id={session.id} view={session.shoe} /></div>
        {/if}
        {#if prep}
          <dl class="prep">
            {#if session.fuelling}
              <!-- The prescribed fuelling dose (gap 12), read BEFORE the session, which is the point of
                   prescribing it. Rates only; the recorded side lives in the record. -->
              <div><dt>Fuel</dt><dd><span class="tnum">{fuellingPlanLabel(session.fuelling)}</span>{#if session.fuelling.notes}<span class="soft">. {session.fuelling.notes}</span>{/if}</dd></div>
            {/if}
            {#if session.equipment?.length}<div><dt>Gear</dt><dd>{session.equipment.join(", ")}</dd></div>{/if}
          </dl>
        {/if}
      </div>
    </section>
  {/if}
{/snippet}

{#snippet record()}
  <!-- The post-session record, on every sport but strength, whose log collects the same three
       fields beside its sets. Offered once the session has an activity behind it, and attached
       to the activity, the handle that survives a retransform. Keyed: the card holds
       per-activity draft, hydration and save-queue state that must never carry over. -->
  {#if recorded}
    {#key session.activity_key}
      <section class="card">
        <SessionReportCard
          activityKey={session.activity_key}
          sport={session.sport}
          durationMinutes={session.recording?.duration_min ?? session.duration_min ?? 0}
          plannedFuelling={session.fuelling ?? null}
        />
      </section>
    {/key}
  {/if}
{/snippet}

{#snippet foot()}
  <!-- Last, and quiet: the athlete's notes and how the session came to be as it is (UI review
       2026-12-02), under the sections and below their headings' weight (the design critic of 2026-12-03:
       headed alike, the foot competed with the session). Adding a note is an inline action, an
       underlined word (DESIGN.md, principle 4), on a session with no record of its own yet: the record
       has a Notes field, and both reach the athlete's Claude in one list. Unnamed: a name holding
       "notes" would compete with that field for the label. -->
  {#if comments.length || noting || session.changes?.length}
    <section class="card foot">
      {#if comments.length}
        <ol class="notes">
          {#each comments as c (c.id)}
            <li class="comment">
              <p class="cbody">{c.body}</p>
              <span class="cmeta">{fmtDate(localToday(new Date(c.created_at)))}</span>
            </li>
          {/each}
        </ol>
      {/if}
      {#if noting}
        <div class="noterow">
          <button type="button" class="addnote" aria-expanded={noteOpen} aria-controls="{uid}-note" onclick={openNote}>Add a note</button>
        </div>
        <div class="note" id="{uid}-note" hidden={!noteOpen}>
          <textarea class="cinput" id="comment-{session.id}" name="comment" aria-label="Your note about this session"
                    bind:value={draft} bind:this={noteBox} rows="3"
                    aria-describedby={askedForNote && !draft.trim() ? `${uid}-need` : undefined}></textarea>
          <div class="noteacts">
            <Button variant="secondary" busy={sending} onclick={submit}>Add</Button>
          </div>
          {#if askedForNote && !draft.trim()}<p class="need" id="{uid}-need" role="alert">Write a note first.</p>{/if}
          {#if commentError}<p class="writeerror" role="alert">{commentError}</p>{/if}
        </div>
      {/if}
      {#if session.changes?.length}
        <div class="changesrow"><SessionChanges changes={session.changes} /></div>
      {/if}
    </section>
  {/if}
{/snippet}

{#snippet about()}
  <!-- The explanation (UX-008): the purpose, and the plan's why folded under it, one section under the
       sheet's one heading (the design audit of 2026-12-03: a heading, a grey label and glyph rows read as
       three systems). With no purpose, the why heads its own section. Once done, whether the session did it. -->
  {#if purpose || notes.length}
    <section class="card" aria-labelledby="{uid}-about">
      {#if purpose}
        <h2 class="h" id="{uid}-about">Purpose</h2>
        <p class="abt">{purpose}</p>
        {#if notes.length}
          <div class="whyfold"><Fold open={whyOpen} controls="{uid}-why" ontoggle={() => (whyOpen = !whyOpen)}>Why this session?</Fold></div>
        {/if}
      {:else}
        <h2 class="h fh" id="{uid}-about">
          <Fold title open={whyOpen} controls="{uid}-why" ontoggle={() => (whyOpen = !whyOpen)}>Why this session?</Fold>
        </h2>
      {/if}
      {#if notes.length}
        <div class="whytext" id="{uid}-why" hidden={!whyOpen}>
          {#each notes as para, i (i)}<p>{para}</p>{/each}
        </div>
      {/if}
      {#if executed && !logging}<SessionAssessment id={session.id} notes={savedNotes} {refreshVersion} />{/if}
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
      <!-- Once done, the counts are the plan's, said as the main set's are (the audit of 2026-12-03). -->
      {#if executed}<p class="ms-name">{planned ?? "Planned"}</p>{/if}
      <div class="ms-figs">
        <FigureBlock value={counts.exercises} caption={counts.exercises === 1 ? "Exercise" : "Exercises"} size="normal" />
        {#if counts.sets}<FigureBlock value={counts.sets} caption={counts.optional ? "Required sets" : counts.sets === 1 ? "Set" : "Sets"} size="normal" />{/if}
        {#if counts.optional}<FigureBlock value={counts.optional} caption="Optional" size="normal" />{/if}
      </div>
    </section>
  {/if}
{/snippet}

{#snippet card()}
  <SessionHero {session} {photo} {eyebrow} {details} figures={heroFigures} done={session.status === "completed" && !logging}
               badge={logging || ["partial", "modified", "missed"].includes(session.status) ? status : null}
               recorded={spread} stated={mainAmount ? main.top : null}
               lead={spread ? (planned ? plannedRow : null) : main || counts?.exercises ? mainRow : null} />
{/snippet}

{#snippet happened()}
  <!-- The session's action comes first, directly under its card, on a session of today or before:
       after training the athlete opens it for that, and it sat two screens down, under the plan (the
       design critic of 2026-12-02). A session still ahead has none, and reads as before. -->
  {#if actions?.swim}
    <!-- A swim's finishing, in one card: what was swum, sent (the primary while the swim is not done,
         and on a swim marked done by hand a report that upgrades the mark in place), or, without the
         sets, marked completed. With its sets logged it stands after the result, folded (`filed`), moved
         by its order alone: the toggle in it keeps its place in the page and the focus. -->
    <section class="card" class:later={filed} aria-label={filed ? "Change what you swam" : "Log what you swam"}>
      {#if filed}
        <h2 class="h fh"><Fold title open={rewritingOpen} controls="{uid}-swum" ontoggle={() => (rewriting = !rewriting)}>Change what you swam</Fold></h2>
      {/if}
      <div class="swum" id="{uid}-swum" hidden={!rewritingOpen}>
        <SwimReportComposer {session} primary={actions.primary?.kind === "swim"} title={filed ? "Write the whole swim again" : undefined} />
        {#if actions.toggle}
          <div class="orrow" bind:this={toggleBox}>
            <span class="or">{filed ? "Recorded with its sets" : actions.toggle.done ? "Marked without the sets" : "Or, without the sets"}</span>
            {@render toggleButton("secondary", false)}
            {#if tickError}<p class="writeerror" role="alert">{tickError}</p>{/if}
          </div>
        {/if}
      </div>
    </section>
  {/if}
  {#if actions?.primary?.kind === "start" || actions?.primary?.kind === "resume"}
    <!-- A strength session of the day starts here, on its first screen: it opens one set at a time. -->
    <div class="actions">
      {#if actions.primary.kind === "start"}
        <Button variant="primary" full onclick={() => openLog({ start: true })}>Start session</Button>
        <button type="button" class="addnote after" onclick={() => sets?.scrollIntoView({ block: "start", behavior: "smooth" })}>Log it afterwards</button>
      {:else}
        <Button variant="primary" full aria-describedby="{uid}-at" onclick={() => openLog()}>Resume</Button>
        <p class="at" id="{uid}-at">{strengthLog.whereLine}</p>
      {/if}
    </div>
  {/if}
  {#if actionRow}
    <!-- Marking it done by hand: one toggle in one place, whatever its look, so a mark or an unmark
         changes its look, never the button, and the focus stays on it; the result a mark brings, and
         the recording behind it, appear under it. -->
    <div class="actions">
      <div class="toggle" bind:this={toggleBox}>
        {@render toggleButton(toggleLook, true)}
        {#if tickError}<p class="writeerror" role="alert">{tickError}</p>{/if}
      </div>
    </div>
  {/if}

  {#if told || drawn}
    <!-- What happened, against the plan: the result comes before the explanation (UX-004). -->
    <section class="card" aria-labelledby="{uid}-result">
      <h2 class="h" id="{uid}-result">How it went</h2>
      {#if told}
        <ExecutionSummary execution={session.execution} status={session.status} sport={session.sport}
                          marked={session.marked === true} plannedDistance={planDistance(session)}
                          omit={recording ? ["duration", "distance", "load"] : stated} />
      {/if}
      {#if drawn}<Recording {recording} {session} />{/if}
    </section>
  {/if}

  {#if !spread}
    <!-- A strength log is the session's action: its purpose comes before it (UX-004). -->
    {#if kind === "strength"}{@render about()}{/if}
    {@render structure()}
    {@render kit()}
    {#if kind !== "strength"}{@render about()}{/if}
    {#if recording}{@render more()}{/if}
    {@render record()}
    {@render foot()}
  {/if}
{/snippet}

{#snippet more()}<RecordingMore {recording} {session} />{/snippet}

{#snippet plan()}
  <!-- The plan it was done from, whole: it was folded to a line, and another tap to read. -->
  {@render about()}
  {@render structure()}
  {@render kit()}
  {@render foot()}
{/snippet}

<div class="detail">
  {#if !session}
    <!-- The route names a session the plan no longer holds (a deleted or rewritten week). -->
    <section class="card gone" aria-labelledby="{uid}-gone">
      <h2 class="gone-title" id="{uid}-gone">This session is not in your plan</h2>
      <p class="gone-line">It may have been moved or replaced. Your week shows what is planned now.</p>
      <Button variant="primary" full onclick={() => goTo({ kind: "calendar" })}>Open your week</Button>
    </section>
  {:else}
    <DetailColumns {spread} bare={!told && !drawn} {card} main={happened} {more} own={record} {plan} />
  {/if}
</div>
<!-- Outside the column: its container would hold a fixed view inside itself. -->
{#if live}<StrengthLive {session} log={strengthLog} onclose={oncloselog} />{/if}

<style>
  /* The shell's column (`--column`, desk.js: 640 px up to a desktop's), centred beside the side navigation;
     the columns (DetailColumns) key on this width, not the window's. */
  .detail { width: 100%; max-width: var(--column, 640px); margin: 0 auto; display: flex; flex-direction: column;
            gap: var(--space-4); min-width: 0; overflow-x: clip; container-type: inline-size; }

  .card { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5) var(--space-5); }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  /* The why's fold where it heads its own section: the fold takes the heading's own type. */
  .fh { margin: calc(-1 * var(--space-2)) 0; }
  .fh :global(.fold) { font: inherit; }
  .planned { margin: 0; padding-top: var(--space-3); border-top: 1px solid var(--divider); font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  :global(.hero.done) .planned { border-top-color: var(--done-soft); }
  .asked { margin: calc(-1 * var(--space-2)) 0 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .steps { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }

  /* The main set inside the session card: its name, then its key figures in a row. */
  .mainset { display: flex; flex-direction: column; gap: var(--space-2); padding-top: var(--space-3);
             border-top: 1px solid var(--divider); }
  /* On the done surface the plain hairline is lighter than the card and vanished (the design critic of
     2026-12-02); the done colour's soft tint draws it. */
  :global(.hero.done) .mainset { border-top-color: var(--done-soft); }
  .ms-name { margin: 0; font: 600 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .ms-figs { display: flex; flex-wrap: wrap; align-items: flex-end; column-gap: var(--space-5); row-gap: var(--space-3); }

  .plain { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }

  /* The kit: the shoe's row and the prep list share one label column. */
  .kit { display: flex; flex-direction: column; min-width: 0; }
  .kit > * + * { margin-top: var(--space-3); padding-top: var(--space-3); border-top: 1px solid var(--divider); }
  .prep { margin: 0; display: flex; flex-direction: column; gap: var(--space-2); }
  .prep > div { display: grid; grid-template-columns: 56px minmax(0, 1fr); column-gap: var(--space-3); align-items: baseline; }
  .prep dt { font: 600 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .prep dd { margin: 0; font: 500 var(--fs-body)/1.45 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .soft { font-weight: 400; color: var(--ink-1); }

  .abt { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; text-wrap: pretty; }
  .whytext { display: flex; flex-direction: column; gap: var(--space-2); padding-bottom: var(--space-2);
             font: 400 var(--fs-body)/1.55 var(--font-ui); color: var(--ink-1); white-space: pre-line; overflow-wrap: anywhere; }
  .whytext p { margin: 0; }
  .whytext[hidden] { display: none; }

  /* The actions: the session's one primary action, then what else it offers. */
  .actions { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5); }
  .toggle { display: flex; flex-direction: column; }
  .at { margin: 0; font: 500 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-2); text-align: center; }
  .addnote.after { align-self: center; }
  .swum { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .swum[hidden] { display: none; }
  /* A swim's other way to finish, under its report: the words, and the toggle beside them. */
  .orrow { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--space-2) var(--space-3);
           margin-top: var(--space-2); padding-top: var(--space-4); border-top: 1px solid var(--divider); }
  .or { font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .orrow .writeerror { flex-basis: 100%; }
  /* A write that did not land: quiet, beside its control, as the strength log's save error. */
  .writeerror { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .need { margin: var(--space-1) 0 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-1); }
  .toggle .writeerror { margin-top: var(--space-2); text-align: center; }
  .withicon { display: inline-flex; align-items: center; gap: var(--space-2); }
  .withicon svg { width: 22px; height: 22px; flex: 0 0 auto; fill: none; stroke: currentColor; stroke-width: 1.8;
                  stroke-linecap: round; stroke-linejoin: round; }

  /* The foot: the notes, the underlined word that opens the note's box, then the changes under a hairline. */
  .foot { gap: var(--space-2); padding-top: var(--space-3); padding-bottom: var(--space-3); }
  .noterow { display: flex; }
  .addnote { display: inline-flex; align-items: center; min-height: 44px; padding: 0; background: none; border: none;
             cursor: pointer; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0);
             text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .addnote:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .changesrow:not(:first-child) { border-top: 1px solid var(--divider); padding-top: var(--space-1); }
  /* The why, folded under the purpose it explains. */
  .whyfold { margin: calc(-1 * var(--space-2)) 0; }
  .note { display: flex; flex-direction: column; gap: var(--space-2); }
  .note[hidden] { display: none; }
  .noteacts { display: flex; flex-wrap: wrap; align-items: center; column-gap: var(--space-3); }
  .noteacts :global(.reason) { margin-top: 0; }
  .cinput { min-width: 0; min-height: 88px; resize: vertical; padding: var(--space-2) var(--space-3);
            background: var(--surface); border: 1px solid var(--border-control); border-radius: var(--r-input);
            font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); }
  .cinput:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .notes { margin: 0; list-style: none; padding: 0; display: flex; flex-direction: column; }
  .comment { display: flex; flex-direction: column; gap: var(--space-1); padding: var(--space-2) 0; }
  .comment + .comment { border-top: 1px solid var(--divider); }
  .cbody { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); white-space: pre-wrap; overflow-wrap: anywhere; }
  .cmeta { font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }

  /* A session the plan no longer holds: its card in the phone's column at every width. */
  .gone { gap: var(--space-3); width: 100%; max-width: 640px; margin: 0 auto; }
  .gone-title { margin: 0; font: 700 var(--fs-title)/1.1 var(--font-display); font-stretch: var(--display-stretch);
                word-spacing: var(--display-word-space); color: var(--ink-0); }
  .gone-line { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
