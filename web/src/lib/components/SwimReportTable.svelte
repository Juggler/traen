<script>
  // The athlete's swim, as it was understood.
  //
  // ONE component, two states. `draft` is what they confirm; `settled` is what
  // they read three weeks later. They have to be the same rendering or the
  // confirmation means nothing — two components would drift, and the drift
  // would land on the table that says what the training was.
  //
  // For swim this REPLACES SetTableCompare and absorbs its per-rep outcome dots.
  // Two set tables on one session share a vocabulary, sit adjacent, differ
  // subtly, and on a phone are both nine points of grey; merged, each row
  // answers "what did you swim?" and "did you do the session?" in one pass.
  import { hms } from "../durations.js";
  import { outcomeTone } from "../status.js";
  import { outcomeSummary } from "../sessionView.js";
  import { whole } from "../units.js";

  // `swumSeconds` / `estimatedTss` come from the gate and are only available on
  // a draft. In the settled state ExecutionSummary already carries duration and
  // load as Planned → Completed, and repeating them here would state the same
  // number twice in two different framings.
  // `selected` maps set order → the option string the athlete picked. It is
  // owned by the parent so every question keeps its answer while the next one
  // is answered — the chips are a form, not a radio group of one.
  let {
    report, compare = [], flags = [], state = "settled",
    swumSeconds = null, estimatedTss = null, onchoose = null, selected = {},
  } = $props();

  const sets = $derived(report?.sets ?? []);

  // Each rep's outcome stands beside the set it was swum in (`done_in`: the Nth work or technique set of
  // the report, `swim_report.build_interval_analysis`). A planned rep that was not swum stands with the
  // rest of its set, and a planned set of which nothing was swum on a line of its own. Never by the sets'
  // place in the two lists: with one planned set left out, every mark after it stood beside the wrong set.
  const compared = $derived.by(() => {
    const work = sets.filter((s) => ["work", "technique"].includes(s.intent)).map((s) => s.order);
    const beside = {};
    const left = [];
    for (const { label, outcomes = [], done_in = [] } of compare) {
      const reps = outcomes.map((outcome, i) => ({ outcome, order: work[done_in[i] - 1] }));
      const home = reps.findLast((r) => r.order && r.outcome !== "extra")?.order;
      for (const { outcome, order = home } of reps) if (order) (beside[order] ??= []).push(outcome);
      const missed = home ? [] : reps.filter((r) => !r.order).map((r) => r.outcome);
      if (missed.length) left.push({ label, outcomes: missed });
    }
    return { beside, left };
  });

  const flagsByOrder = $derived.by(() => {
    const out = {};
    for (const f of flags) {
      if (f.severity === "info") continue;
      (out[f.set_order ?? 0] ??= []).push(f);
    }
    return out;
  });
  const sessionFlags = $derived(flagsByOrder[0] ?? []);

  const INTENT = {
    warmup: "Warm-up", work: "Work", recovery: "Easy", cooldown: "Cool-down", technique: "Technique",
  };

  const stated = (set, field) => (set.stated ?? []).includes(field);
  // A number the fill supplied to meet the athlete's totals (WP13): never stated,
  // so drawn like any estimate, dotted, and said as one for a screen reader.
  const filled = (set, field) => (set.estimated ?? []).includes(field);

  // Rest and send-off are one clock under two names: `resolve_set` derives rest
  // from the send-off and never reads rest_seconds once one is present, so
  // showing both would put a number here that changes nothing downstream.
  function timing(s) {
    if (s.send_off_seconds != null) {
      return { label: `on ${hms(s.send_off_seconds)}`, isStated: stated(s, "send_off_seconds") };
    }
    if (s.rest_seconds != null) {
      return { label: `${Math.round(s.rest_seconds)} s rest`, isStated: stated(s, "rest_seconds") };
    }
    return null;
  }

  function repTime(s) {
    if (s.rep_seconds_each?.length) {
      return { label: s.rep_seconds_each.map(hms).join(" / "), isStated: stated(s, "rep_seconds_each") };
    }
    if (s.rep_seconds != null) {
      return { label: hms(s.rep_seconds), isStated: stated(s, "rep_seconds") };
    }
    return null;
  }

  // The repeat dimensions and the distance, each with its own provenance: in
  // "16 × 25 m" the 16 may be the fill's while the 25 m is the athlete's.
  const dims = (s) => {
    const rounds = s.rounds ?? 1;
    const reps = s.reps ?? 1;
    const parts = [];
    if (rounds > 1) parts.push({ text: `${rounds}`, est: false });
    if (reps > 1 || rounds > 1) parts.push({ text: `${reps}`, est: filled(s, "reps") });
    parts.push(s.rep_distance_m
      ? { text: `${s.rep_distance_m} m`, est: filled(s, "rep_distance_m") }
      : { text: "—", est: false });
    return parts;
  };

  const totalDistance = $derived(
    sets.reduce((t, s) => t + (s.rep_distance_m ?? 0) * (s.rounds ?? 1) * (s.reps ?? 1), 0),
  );

  // Said once, plainly: which totals the dotted numbers were filled in to meet.
  const filledTo = $derived.by(() => {
    if (report?.fill_version == null) return null;
    const totals = [];
    if (report.total_distance_m) totals.push(`${whole(report.total_distance_m)} m`);
    if (report.total_minutes) totals.push(`${report.total_minutes} min`);
    return totals.length ? `Filled in to match ${totals.join(" in ")}` : "Filled in where you gave no number";
  });
</script>

{#snippet outcomes(list)}
  {#if list}
    <span class="outcomes">
      <span class="dots" aria-hidden="true">
        {#each list as o, j (j)}<span class="dot" style="background:{outcomeTone(o)}" title={o.replaceAll("_", " ")}></span>{/each}
      </span>
      <span class="words">{outcomeSummary(list)}</span>
    </span>
  {/if}
{/snippet}

<div class="wrap" class:draft={state === "draft"}>
  <div class="cap">
    {state === "draft" ? "Is this right?" : "What you swam"}
  </div>
  {#if filledTo}<p class="filled">{filledTo}</p>{/if}

  <div class="rows">
    {#each sets as s (s.order)}
      {@const rt = repTime(s)}
      {@const tm = timing(s)}
      <div class="row">
        <span class="ix">{INTENT[s.intent] ?? s.intent}</span>
        <span class="dim tnum">{#each dims(s) as p, k (k)}{#if k}{" × "}{/if}{#if p.est}<span class="inferred">{p.text}<span class="sr">, estimated</span></span>{:else}{p.text}{/if}{/each}</span>
        <span class="times">
          {#if rt}<span class="tnum" class:inferred={!rt.isStated}>{rt.label}{#if !rt.isStated}<span class="sr">, estimated</span>{/if}</span>{/if}
          {#if tm}<span class="tnum off" class:inferred={!tm.isStated}>{tm.label}{#if !tm.isStated}<span class="sr">, estimated</span>{/if}</span>{/if}
          {#if s.break_after_seconds}<span class="tnum off inferred">then {hms(s.break_after_seconds)} break<span class="sr">, estimated</span></span>{/if}
        </span>
        <span class="tags">
          {#if s.stroke && s.stroke !== "free"}<span class="chip">{s.stroke}</span>{/if}
          {#each s.equipment ?? [] as e}<span class="chip">{e.replaceAll("_", " ")}</span>{/each}
        </span>
        {@render outcomes(compared.beside[s.order])}
      </div>

      <!-- Keyed by place: the model may raise one code twice on a set (two unknown words in one
           line), and two readings may be written alike. -->
      {#each flagsByOrder[s.order] ?? [] as f, fi (fi)}
        <div class="flag" class:blocking={f.severity === "blocking"}>
          <p class="fmsg">{f.message}</p>
          {#if f.severity === "ask" && f.options?.length}
            <div class="opts" role="radiogroup" aria-label="Which reading is right?">
              {#each f.options as opt, oi (oi)}
                <button
                  class="opt"
                  class:chosen={selected[s.order] === opt}
                  role="radio"
                  aria-checked={selected[s.order] === opt}
                  onclick={() => onchoose?.(s.order, opt)}
                >{f.option_labels?.[oi] ?? opt}</button>
              {/each}
            </div>
          {/if}
        </div>
      {/each}
    {/each}
    {#each compared.left as p, i (i)}
      <div class="row">
        <span class="ix">Not swum</span>
        <span class="planned">{p.label ?? "A planned set"}</span>
        {@render outcomes(p.outcomes)}
      </div>
    {/each}
  </div>

  {#each sessionFlags as f, fi (fi)}
    <p class="fmsg" class:blocking={f.severity === "blocking"}>{f.message}</p>
  {/each}

  <div class="totals tnum">
    <span>{whole(totalDistance)} m</span>
    {#if swumSeconds}<span>{hms(swumSeconds)} swum</span>{/if}
    <!-- Named, not hidden: a coached swim runs 10-15% dead time, and saying so
         is how the envelope stays honest rather than looking like a bad parse. -->
    {#if report?.dead_time_seconds}<span>{hms(report.dead_time_seconds)} unaccounted</span>{/if}
    {#if estimatedTss}<span>{Math.round(estimatedTss)} TSS</span>{/if}
  </div>

  {#if report?.text}
    <details class="verbatim">
      <summary>What you wrote</summary>
      <p class="vtext">{report.text}</p>
    </details>
  {/if}
</div>

<style>
  /* m003 TASK-011: sentence case, the type scale, and a chosen reading marked as Today's inbox marks
     a chosen answer: the accent's edge and tint with ink text, and its own words. */
  .wrap { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .wrap.draft { padding: var(--space-3) var(--space-4); border-radius: var(--r-inner); background: var(--surface-2); }
  /* Wide sets scroll inside their own box, never the page. */
  .rows { display: flex; flex-direction: column; overflow-x: auto; }
  .row { display: flex; flex-wrap: wrap; align-items: baseline; column-gap: var(--space-3); row-gap: 2px;
         padding: var(--space-2) 0; border-top: 1px solid var(--divider); }
  .ix { flex: 0 0 76px; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .dim { flex: 0 0 auto; min-width: 96px; font: 700 var(--fs-ui) var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .times { display: inline-flex; gap: var(--space-2); align-items: baseline; }
  .times span { font: 500 var(--fs-ui) var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .times .off { color: var(--ink-1); }
  /* Provenance in ink, not in a legend: a value the athlete did not state is
     quieter and dotted. Only a STATED pace may ever anchor a threshold, so the
     distinction has to be unmistakable without anything to read. A count or a
     distance the fill supplied (WP13) is drawn the same way, and every estimate
     is said as one to a screen reader (.sr). */
  .times .inferred { color: var(--ink-2); border-bottom: 1px dotted var(--border-control); }
  .dim .inferred { font-weight: 600; color: var(--ink-1); border-bottom: 1px dotted var(--border-control); }
  .filled { margin: 0; font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-1); }
  .tags { display: inline-flex; gap: var(--space-1); flex: 1 1 auto; }
  .chip { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-1); background: var(--surface-2);
          border-radius: var(--r-chip); padding: 2px var(--space-2); }
  .planned { flex: 1 1 200px; min-width: 0; font: 400 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .outcomes { display: inline-flex; align-items: center; gap: var(--space-2); }
  .dots { display: inline-flex; gap: var(--space-1); flex: 0 0 auto; }
  .dot { width: 10px; height: 10px; border-radius: 50%; }
  .words { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .flag { margin: var(--space-1) 0 var(--space-2); }
  .fmsg { margin: 0; font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-1); }
  .fmsg.blocking, .flag.blocking .fmsg { color: var(--ink-0); font-weight: 600; }
  .opts { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }
  .opt { min-height: 44px; padding: 0 var(--space-4); font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-0);
         background: var(--surface); border: 1.5px solid var(--border-control); border-radius: var(--r-control); cursor: pointer; }
  .opt:hover { background: var(--surface-2); }
  .opt:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* The chosen chip has to read as chosen after focus moves to the NEXT
     question: a focus ring alone looked like a selection that kept being
     taken away. */
  .opt.chosen { background: var(--accent-chip-bg); border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); font-weight: 700; }
  .opt.chosen:hover { background: var(--accent-chip-bg); }
  .totals { display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-4); padding-top: var(--space-2);
            border-top: 1px solid var(--divider); font: 600 var(--fs-small) var(--font-ui); font-variant-numeric: tabular-nums;
            color: var(--ink-1); }
  .verbatim summary { display: flex; align-items: center; min-height: 44px; cursor: pointer;
                      font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); }
  .verbatim summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .vtext { margin: 0; font: 400 var(--fs-small)/1.5 var(--font-ui); color: var(--ink-1); white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
