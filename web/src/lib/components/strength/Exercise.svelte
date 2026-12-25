<script>
  // One exercise: its rep max and how it moved, the test and the maxes typed in (MaxCard.svelte), and what was
  // lifted each session, each row that session's page.
  import { routeHash } from "../../routes.js";
  import { about, basis, dayOf, lifted, range } from "../../strengthScreen.js";
  import { count } from "../../words.js";
  import FigureBlock from "../FigureBlock.svelte";
  import Fold from "../Fold.svelte";
  import MaxCard from "./MaxCard.svelte";
  import MaxChart from "./MaxChart.svelte";

  let { exercise, today } = $props();
  // The sessions the list shows open.
  const SHOWN = 10;
  let all = $state(false);
  const best = $derived(exercise.best);
  const later = $derived(exercise.sessions.slice(SHOWN));
</script>

{#snippet sessions(list)}
  <ul class="rows">
    {#each list as s (s.activity_key)}
      <li>
        <a class="row" href={routeHash(s.session_id ? { kind: "session", id: s.session_id } : { kind: "activity", key: s.activity_key })}>
          <span class="day tnum">{dayOf(s.date, today)}</span>
          <span class="sets tnum">{s.sets}</span>
          <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
        </a>
      </li>
    {/each}
  </ul>
{/snippet}

<div class="page">
  <div class="stack">
    <section class="card lead" aria-labelledby="exercise-title">
      <h2 id="exercise-title">{exercise.title}</h2>
      {#if exercise.one || best}
        <div class="figures">
          {#if exercise.one}
            <FigureBlock size="normal" value={about(exercise.one.load)} unit={exercise.unit} caption={["1 rep max", range(exercise.one)]} />
            <FigureBlock size="normal" value={about(exercise.three.load)} unit={exercise.unit} caption={["3 rep max", range(exercise.three)]} />
          {/if}
          {#if exercise.tested}
            <FigureBlock size="normal" value={lifted(exercise.tested.load)} unit={exercise.unit} caption={["Tested max", dayOf(exercise.tested.date, today)]} />
          {:else if best}
            <FigureBlock size="normal" value={lifted(best.load)} unit={exercise.unit} caption={["Heaviest set", count(best.reps, "rep"), dayOf(best.date, today)]} />
          {/if}
        </div>
      {/if}
      {#if exercise.one}<p class="basis">{basis(exercise, today)}</p>{/if}
      <MaxChart {exercise} {today} />
    </section>
    {#if exercise.estimated}<MaxCard {exercise} {today} />{/if}
  </div>
  <section class="card list" aria-labelledby="exercise-sessions">
    <h3 id="exercise-sessions">{count(exercise.sessions.length, "session")}</h3>
    {@render sessions(exercise.sessions.slice(0, SHOWN))}
    {#if later.length}
      <Fold open={all} controls="exercise-later" ontoggle={() => (all = !all)}>{count(later.length, "earlier session")}</Fold>
      <div id="exercise-later" hidden={!all}>{#if all}{@render sessions(later)}{/if}</div>
    {/if}
  </section>
</div>

<style>
  .page { display: grid; gap: var(--space-4); align-items: start; width: 100%; container-type: inline-size; }
  .stack { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  @media (min-width: 1000px) { .page { grid-template-columns: minmax(0, 7fr) minmax(0, 5fr); gap: var(--space-5); } }
  .lead, .list { padding: var(--space-5); }
  h2 { margin: 0; font: 800 var(--fs-title)/1.1 var(--font-display); font-stretch: var(--display-stretch); word-spacing: var(--display-word-space); color: var(--ink-0); }
  h3 { margin: 0 0 var(--space-1); font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(88px, 1fr)); gap: var(--space-3); margin-top: var(--space-4); }
  .basis { margin: var(--space-3) 0 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .rows { list-style: none; margin: 0; padding: 0; }
  li + li, .rows + :global(.fold) { border-top: 1px solid var(--divider); }
  .row { display: flex; align-items: center; gap: var(--space-3); min-height: 48px; padding: var(--space-2) 0; color: inherit; text-decoration: none; }
  .row:hover .sets { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .day { flex: 0 0 78px; font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); }
  .sets { flex: 1 1 auto; min-width: 0; font: 600 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-0); }
  .chev { flex: 0 0 auto; width: 16px; height: 16px; fill: none; stroke: var(--ink-3); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
