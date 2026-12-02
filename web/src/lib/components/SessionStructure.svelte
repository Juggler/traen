<script>
  // A session's structure, as a table of its steps (m003 UX-008, FEAT-004), set as a set sheet (UI
  // review 2026-12-02): each step numbered, its amount leading in a column of its own, right-aligned
  // in tabular figures so the distances line up down the table, and its name beside it; under the
  // name its target (absolute, with the relative target beside it, or the relative one labelled as
  // such), then one quiet spec line with the rest between its efforts, its send-off and an RPE, said
  // once each. A regular set reads as one row ("8 × 100 m", 1:55 /100 m, "20 s rest between"); an
  // irregular one lists its steps under its name, their amounts in the same column. The main
  // effort's step sits on a panel with its number in ink. Every number is a structured field the
  // server wrote (StepView), never a description; the expected line (session stimulus W2b) sits under
  // the target it predicts, never in its place. A swim drill is titled by the drill itself, its
  // focus under it ("2 × 50 m", Catch-up, "Focus: …"), and the kit a set needs is a row of chips on
  // that set, not fine print. What a send-off is, is said once, under the table.
  import ExpectedLine from "./ExpectedLine.svelte";
  import Parts from "./Parts.svelte";
  import { amountOf, extraTargets, restWords, setSummary, targetParts } from "../sessionView.js";
  import { targetWords } from "../words.js";

  /** `main` is the index of the top-level step that holds the session's main effort, or null. */
  let { steps = [], main = null } = $props();

  /** A regular set's kit, said once: the set's own and what its effort and rest name. */
  const setKit = (group, set) => [...new Set([
    ...(group.equipment ?? []), ...(set.effort.equipment ?? []), ...(set.rest?.equipment ?? []),
  ])];
  const isRest = (step) => step.kind === "rest" || step.intent === "recovery" || step.intent === "rest";
  /** The step's fine print: its cue, stroke and other targets. */
  const meta = (step) => [
    step.cue,
    step.stroke && !/^free/i.test(step.stroke) ? step.stroke.replace(/_/g, " ") : null,
    ...extraTargets(step),
  ].filter(Boolean);
  /** "No target" for a work step with neither a target nor an RPE, as the spec line's first word. */
  const untargeted = (step) => !step.intensity_target && !step.rpe && !isRest(step) && !step.drill;
  /** Whether a name the plan wrote already says the send-off ("100 @ 1:40, on 1:55"): the row then
   *  says it once, in the plan's words. */
  const says = (name, sendOff) => !!name && String(name).toLowerCase().includes(`on ${String(sendOff).toLowerCase()}`);
  /** Whether any set, at any depth, has a send-off: the table then says once what one is. */
  const sendOffs = (list) => (list ?? []).some((s) => s.kind === "group" && (s.send_off || sendOffs(s.children)));
  const explained = $derived(sendOffs(steps));
  /** The rest between a set's efforts, with the recovery's target: "5 min recovery between, 130 W (52% FTP)".
   *  One part of the spec line; a line too narrow for it breaks it before the target, never inside it. */
  const between = (rest) => {
    if (!rest) return null;
    const at = targetWords(rest.intensity_target)?.replace(/ /g, " ");
    return `${restWords(rest)} between${at ? `, ${at}` : ""}`;
  };
</script>

{#snippet target(step)}
  {@const t = targetParts(step.intensity_target)}
  {#if t}
    <p class="target" class:relative={t.relative}>
      <span class="tv tnum">{t.value}</span>{#if t.unit}<span class="tu">{t.unit}</span>{/if}<span class="tn">{t.note}</span>
    </p>
  {/if}
{/snippet}

{#snippet spec(parts)}
  {#if parts.some(Boolean)}<p class="spec tnum"><Parts {parts} /></p>{/if}
{/snippet}

{#snippet kit(items)}
  {#if items?.length}
    <ul class="kit" aria-label="Kit">
      {#each [...new Set(items)] as item (item)}<li class="chip">{item[0].toUpperCase() + item.slice(1)}</li>{/each}
    </ul>
  {/if}
{/snippet}

{#snippet head(step, name)}
  {#if step.drill}
    <p class="nm">{step.drill.name}<span class="tag">Drill</span></p>
    {#if name && name !== step.drill.name}<p class="sub">{name}</p>{/if}
    {#if step.drill.focus}<p class="focus">Focus: {step.drill.focus}</p>{/if}
  {:else}
    <p class="nm">{name}</p>
  {/if}
{/snippet}

{#snippet fine(step)}
  {@const said = meta(step)}
  {#if said.length}<p class="meta">{said.join(" · ")}</p>{/if}
  {#if step.expected}<ExpectedLine expected={step.expected} />{/if}
{/snippet}

{#snippet stepRow(step, no, isMain)}
  <li class="row" class:main={isMain} class:inner={no == null} class:rest={isRest(step)}>
    {#if no != null}<span class="no tnum">{no}</span>{/if}
    <span class="amt tnum">{amountOf(step) ?? ""}</span>
    <div class="cell">
      {@render head(step, step.name)}
      {@render kit(step.equipment)}
      {@render target(step)}
      {@render spec([untargeted(step) ? "No target" : null, step.rpe])}
      {@render fine(step)}
    </div>
  </li>
{/snippet}

{#snippet groupRow(group, no, isMain)}
  {@const set = setSummary(group)}
  <li class="row" class:main={isMain} class:inner={no == null}>
    {#if no != null}<span class="no tnum">{no}</span>{/if}
    <span class="amt tnum">{set ? set.amount : group.count > 1 ? `${group.count} rounds` : group.set_total ?? ""}</span>
    <div class="cell">
      {#if set}
        {@const effort = set.effort}
        {@const named = set.effortName && !effort.drill ? set.effortName : null}
        {#if effort.drill}
          {@render head(effort, set.effortName || group.name)}
        {:else}
          <p class="nm">{group.name || set.effortName || "Set"}</p>
          {#if named}<p class="sub">{named}</p>{/if}
        {/if}
        {@render kit(setKit(group, set))}
        {@render target(effort)}
        {@render spec([
          untargeted(effort) ? "No target" : null,
          between(set.rest),
          group.send_off && !says(named ?? effort.name, group.send_off) ? `On ${group.send_off}` : null,
          effort.rpe,
        ])}
        {@render fine(effort)}
      {:else}
        <p class="nm">{group.name || "Set"}</p>
        {@render kit(group.equipment)}
        {@render spec([
          group.set_total && group.count > 1 ? `${group.set_total} in all` : null,
          group.send_off ? `On ${group.send_off}` : null,
        ])}
      {/if}
    </div>
    {#if !set}
      <ol class="steps">
        {#each group.children as child, i (i)}
          {#if child.kind === "group"}{@render groupRow(child, null, false)}{:else}{@render stepRow(child, null, false)}{/if}
        {/each}
      </ol>
    {/if}
  </li>
{/snippet}

<ol class="structure" aria-label="Session structure">
  {#each steps as step, i (i)}
    {#if step.kind === "group"}{@render groupRow(step, i + 1, i === main)}{:else}{@render stepRow(step, i + 1, i === main)}{/if}
  {/each}
</ol>
{#if explained}
  <p class="note">“On” is a send-off: each rep starts on the pace clock at that interval, and what is left of it is your rest.</p>
{/if}

<style>
  /* The table's columns: the step's number, its amount (as wide as the widest, right-aligned) and the
     rest. Each row, and an irregular set's list of steps, takes the table's own columns (subgrid), so
     every amount lines up in one column, however deep. */
  .structure { list-style: none; margin: 0; padding: 0; display: grid; min-width: 0;
               grid-template-columns: 28px fit-content(45%) minmax(0, 1fr); column-gap: var(--space-3); }
  .row { grid-column: 1 / -1; display: grid; grid-template-columns: 28px 76px minmax(0, 1fr);
         grid-template-columns: subgrid; align-items: baseline; padding: var(--space-3) 0; min-width: 0; }
  .structure > .row + .row { border-top: 1px solid var(--divider); }
  /* The main effort's step: a panel behind its row, a little wider than the table, its number in ink,
     so the eye finds it in the table as in the profile. */
  .structure > .row.main { position: relative; z-index: 0; margin: var(--space-1) 0; }
  .structure > .row.main::before { content: ""; position: absolute; z-index: -1; inset: 0 calc(-1 * var(--space-3));
                                   background: var(--surface-2); border-radius: var(--r-inner); }
  .structure > .row.main, .structure > .row.main + .row { border-top-color: transparent; }
  .no { grid-column: 1; align-self: start; width: 26px; height: 26px; border-radius: var(--r-control);
        display: inline-grid; place-items: center; background: var(--surface-2);
        font: 700 var(--fs-meta)/1 var(--font-ui); color: var(--ink-1); }
  .main .no { background: var(--ink-0); color: var(--surface); }
  .amt { grid-column: -3; text-align: right; overflow-wrap: anywhere;
         font: 700 var(--fs-body)/1.6 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .cell { grid-column: -2; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  /* An irregular set's steps, under its name: no number, their amounts in the table's column. */
  .steps { grid-column: -3 / -1; list-style: none; margin: var(--space-1) 0 0; padding: 0; min-width: 0;
           display: grid; grid-template-columns: 76px minmax(0, 1fr); grid-template-columns: subgrid; }
  .row.inner { padding: var(--space-2) 0; }
  .row.inner .amt { font-weight: 600; }
  .nm { margin: 0; font: 500 var(--fs-body)/1.6 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .target { margin: 0; display: flex; flex-wrap: wrap; align-items: baseline; column-gap: var(--space-1); row-gap: 0; }
  /* The `font` shorthand resets font-variant-numeric, so the tabular digits come after it. */
  .tv { font: 700 var(--fs-body)/1.4 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .tu { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .tn { margin-left: var(--space-2); font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .relative .tv { font-weight: 600; }
  /* Rest, send-off and an RPE: one quiet line, each said once. */
  .spec { margin: 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-1);
          overflow-wrap: anywhere; }
  .sub, .meta, .note { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .note { padding-top: var(--space-3); border-top: 1px solid var(--divider); }
  .tag { margin-left: var(--space-2); padding: 1px var(--space-2); border-radius: var(--r-chip); vertical-align: 1px;
         background: var(--accent-chip-bg); font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--accent-text); }
  .focus { margin: 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .kit { list-style: none; margin: var(--space-1) 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: var(--space-1); }
  .chip { font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); background: var(--surface-2);
          border-radius: var(--r-chip); padding: 2px var(--space-2); }
</style>
