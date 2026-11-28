<script>
  // A session's structure, as a table of its steps (m003 UX-008, FEAT-004): each step numbered,
  // with its exact amount, its target (absolute, with the relative target beside it, or the
  // relative one labelled as such) and, for a set, the rest between its efforts. A regular set
  // reads as one line ("8 × 100 m", 1:55 /100 m, 20 s rest between); an irregular one lists its
  // steps under its name. The main effort's step is marked by its number. Every number is a
  // structured field the server wrote (StepView), never a description; the expected line (session
  // stimulus W2b) sits under the target it predicts, never in its place. A swim drill is titled by
  // the drill itself, its focus under it ("2 × 50 m", Catch-up, "Focus: …"), and the kit a set
  // needs is a row of chips on that set, not fine print.
  import ExpectedLine from "./ExpectedLine.svelte";
  import { amountOf, extraTargets, restWords, setSummary, targetParts } from "../sessionView.js";
  import { targetWords } from "../words.js";

  /** `main` is the index of the top-level step that holds the session's main effort, or null. */
  let { steps = [], main = null } = $props();

  /** A regular set's kit, said once: the set's own and what its effort and rest name. */
  const setKit = (group, set) => [...new Set([
    ...(group.equipment ?? []), ...(set.effort.equipment ?? []), ...(set.rest?.equipment ?? []),
  ])];
  const isRest = (step) => step.kind === "rest" || step.intent === "recovery" || step.intent === "rest";
  /** The step's fine print: its cue, stroke and other targets; its RPE when a target leads. */
  const meta = (step, withRpe) => [
    step.cue,
    step.stroke && !/^free/i.test(step.stroke) ? step.stroke.replace(/_/g, " ") : null,
    ...extraTargets(step),
    withRpe ? step.rpe : null,
  ].filter(Boolean);
</script>

{#snippet target(step)}
  {@const t = targetParts(step.intensity_target)}
  {#if t}
    <p class="target" class:relative={t.relative}>
      <span class="tv tnum">{t.value}</span>{#if t.unit}<span class="tu">{t.unit}</span>{/if}<span class="tn">{t.note}</span>
    </p>
  {:else if step.rpe}
    <p class="target"><span class="tv tnum">{step.rpe}</span></p>
  {:else if !isRest(step) && !step.drill}
    <p class="target none">No target</p>
  {/if}
{/snippet}

{#snippet kit(items)}
  {#if items?.length}
    <ul class="kit" aria-label="Kit">
      {#each items as item (item)}<li class="chip">{item}</li>{/each}
    </ul>
  {/if}
{/snippet}

{#snippet drillHead(drill, name, amount)}
  <p class="line"><span class="nm">{drill.name}<span class="tag">Drill</span></span><span class="amt tnum">{amount ?? ""}</span></p>
  {#if name && name !== drill.name}<p class="sub">{name}</p>{/if}
  {#if drill.focus}<p class="focus">Focus: {drill.focus}</p>{/if}
{/snippet}

{#snippet fine(step)}
  {@const words = meta(step, !!step.intensity_target)}
  {#if words.length}<p class="meta">{words.join(" · ")}</p>{/if}
  {#if step.expected}<ExpectedLine expected={step.expected} />{/if}
{/snippet}

{#snippet stepRow(step, no, isMain)}
  <li class="row" class:main={isMain} class:inner={no == null} class:rest={isRest(step)}>
    {#if no != null}<span class="no tnum">{no}</span>{/if}
    <div class="cell">
      {#if step.drill}
        {@render drillHead(step.drill, step.name, amountOf(step))}
      {:else}
        <p class="line"><span class="nm">{step.name}</span><span class="amt tnum">{amountOf(step) ?? ""}</span></p>
      {/if}
      {@render kit(step.equipment)}
      {@render target(step)}
      {@render fine(step)}
    </div>
  </li>
{/snippet}

{#snippet groupRow(group, no, isMain)}
  {@const set = setSummary(group)}
  <li class="row" class:main={isMain} class:inner={no == null}>
    {#if no != null}<span class="no tnum">{no}</span>{/if}
    <div class="cell">
      {#if set?.effort.drill}
        {@render drillHead(set.effort.drill, group.name || set.effortName, set.amount)}
      {:else}
        <p class="line">
          <span class="nm">{group.name || set?.effortName || "Set"}</span>
          <span class="amt tnum">{set ? set.amount : group.count > 1 ? `${group.count} rounds` : group.set_total ?? ""}</span>
        </p>
      {/if}
      {#if set}
        {#if set.effortName && !set.effort.drill}<p class="sub">{set.effortName}</p>{/if}
        {@render kit(setKit(group, set))}
        {@render target(set.effort)}
        {#if set.rest}
          {@const at = targetWords(set.rest.intensity_target)}
          <!-- The recovery's target stays whole on a narrow screen ("130 W (52% FTP)", never "(52% / FTP)"). -->
          <p class="between tnum">{restWords(set.rest)} between{#if at}, <span class="whole">{at}</span>{/if}</p>
        {/if}
        {#if group.send_off}<p class="between tnum">On {group.send_off} (each rep starts on the clock)</p>{/if}
        {@render fine(set.effort)}
      {:else}
        {@render kit(group.equipment)}
        {#if group.set_total && group.count > 1}<p class="sub tnum">{group.set_total} in all{#if group.send_off}, on {group.send_off}{/if}</p>{/if}
        <ol class="steps">
          {#each group.children as child, i (i)}
            {#if child.kind === "group"}{@render groupRow(child, null, false)}{:else}{@render stepRow(child, null, false)}{/if}
          {/each}
        </ol>
      {/if}
    </div>
  </li>
{/snippet}

<ol class="structure" aria-label="Session structure">
  {#each steps as step, i (i)}
    {#if step.kind === "group"}{@render groupRow(step, i + 1, i === main)}{:else}{@render stepRow(step, i + 1, i === main)}{/if}
  {/each}
</ol>

<style>
  .structure, .steps { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; min-width: 0; }
  .row { display: grid; grid-template-columns: 28px minmax(0, 1fr); column-gap: var(--space-3); align-items: start;
         padding: var(--space-3) 0; min-width: 0; }
  .structure > .row + .row { border-top: 1px solid var(--divider); }
  /* An irregular set's own steps, under its name: no number, a quiet rule on their left. */
  .steps { margin-top: var(--space-2); padding-left: var(--space-3); border-left: 2px solid var(--border-1); }
  .row.inner { grid-template-columns: minmax(0, 1fr); padding: var(--space-2) 0; }
  .no { width: 26px; height: 26px; border-radius: var(--r-control); display: inline-grid; place-items: center;
        background: var(--surface-2); font: 700 var(--fs-meta)/1 var(--font-ui); color: var(--ink-1); }
  /* The main effort's step: its number in ink, so the eye finds it in the table as in the profile. */
  .main .no { background: var(--ink-0); color: var(--surface); }
  .cell { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .line { margin: 0; display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); min-width: 0; }
  .nm { min-width: 0; font: 600 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .rest .nm { font-weight: 500; color: var(--ink-1); }
  .amt { flex: 0 0 auto; font: 700 var(--fs-lead)/1.3 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0);
         white-space: nowrap; text-align: right; }
  .target { margin: 0; display: flex; flex-wrap: wrap; align-items: baseline; column-gap: var(--space-1); row-gap: 0; }
  /* The `font` shorthand resets font-variant-numeric, so the tabular digits come after it. */
  .tv { font: 700 var(--fs-lead)/1.3 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .tu { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .tn { margin-left: var(--space-2); font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .relative .tv { font-weight: 600; }
  .target.none { font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .sub, .meta { margin: 0; font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .between { margin: var(--space-1) 0 0; padding-left: var(--space-2); border-left: 2px solid var(--border-2);
             font: 500 var(--fs-small)/1.4 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-1); }
  .whole { white-space: nowrap; }
  .tag { margin-left: var(--space-2); padding: 1px var(--space-2); border-radius: var(--r-chip); vertical-align: 1px;
         background: var(--accent-chip-bg); font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--accent-text); }
  .focus { margin: 0; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .kit { list-style: none; margin: var(--space-1) 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: var(--space-1); }
  .chip { font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); background: var(--surface-2);
          border-radius: var(--r-chip); padding: 2px var(--space-2); }
  .chip::first-letter { text-transform: uppercase; }
</style>
