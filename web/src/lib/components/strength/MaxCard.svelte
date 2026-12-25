<script>
  // An exercise's max: how to test it, set by set from today's estimate (the server's steps, E-S302), and a max
  // the athlete types in, one to five reps with none left. A typed max is taken back, never changed.
  import { tick } from "svelte";
  import { failureLine } from "../../api.js";
  import { refreshNow } from "../../refresh.svelte.js";
  import { dayOf, lifted, removeMax, saveMax } from "../../strengthScreen.js";
  import Button from "../Button.svelte";
  import Fold from "../Fold.svelte";
  import SegmentedControl from "../SegmentedControl.svelte";

  let { exercise, today } = $props();
  const unit = $derived(exercise.unit ?? "kg");
  const test = $derived(exercise.test);
  const uid = $props.id();
  let testing = $state(false);
  let setting = $state(false);
  let load = $state(null);
  let reps = $state("1");
  // svelte-ignore state_referenced_locally
  let day = $state(today);
  let busy = $state(false);
  let error = $state(null);
  let field = $state();

  async function type(asReps = reps) {
    reps = asReps;
    setting = true;
    await tick();
    field?.focus();
  }
  async function act(write) {
    if (busy) return;
    busy = true;
    error = null;
    try {
      await write();
      await refreshNow();
    } catch (e) {
      error = e.status === 422 ? "Check the weight and the day." : failureLine(e);
    } finally {
      busy = false;
    }
  }
  function submit(event) {
    event.preventDefault();
    if (!load || !day) {
      error = load ? "Pick the day you lifted it." : "Write the weight you lifted.";
      if (!load) field?.focus();
      return;
    }
    act(async () => {
      await saveMax({ exercise: exercise.key, load, unit, reps: Number(reps), lifted_on: day });
      load = null;
      setting = false;
      testing = false;
    });
  }
</script>

<section class="card" aria-label="Your max">
  {#if exercise.testable}
    <Fold title open={testing} controls="{uid}-test" ontoggle={() => (testing = !testing)}>Test your 1 rep max</Fold>
    <div id="{uid}-test" class="fold" hidden={!testing}>
      {#if test}
        <p>Only when rested, with no pain or injury in what the lift loads, and on a machine, in a rack with safeties or with a spotter.</p>
        <ol class="steps">
          {#each test.warm_up as step (step.reps)}
            <li><span>Warm-up</span><b class="tnum">{lifted(step.load)} {unit} × {step.reps}</b></li>
          {/each}
          <li class="first"><span>First single</span><b class="tnum">{lifted(test.first)} {unit} × 1</b></li>
        </ol>
        <p>Rest 3 to 5 minutes, then let the reps you had left choose the next single:</p>
        <ul class="steps">
          <li><span>2 or more left</span><b class="tnum">add {lifted(test.step)} {unit}</b></li>
          <li><span>1 left</span><b class="tnum">add {lifted(test.last_step)} {unit}</b></li>
          <li><span>None left, or a miss</span><b>done</b></li>
          <li><span>Missed the first single</span><b class="tnum">take {lifted(test.step)} {unit} off, once</b></li>
        </ul>
        <p>Your max is the single with none left, or the last one before a miss. Stop after 6 singles: with reps still left then, it is not your max.</p>
        <Button variant="secondary" onclick={() => type("1")}>Save your max</Button>
      {:else}
        <p>First do this lift in three sessions, two of them in the last four weeks, and log the reps you had left. A lift still new to you tests low.</p>
      {/if}
    </div>
  {/if}
  <Fold title open={setting} controls="{uid}-set" ontoggle={() => (setting ? (setting = false) : type())}>Set a max</Fold>
  <form id="{uid}-set" class="fold" hidden={!setting} onsubmit={submit} novalidate>
    <p>The most you lifted, with no rep left. One rep counts as a test.</p>
    <div class="fields">
      <label><span>Weight, {unit}</span>
        <input type="number" inputmode="decimal" min="0" max="1000" step="0.5" bind:this={field} bind:value={load}
               aria-invalid={error && !load ? "true" : undefined} aria-describedby="{uid}-error" /></label>
      <label><span>Day</span><input type="date" max={today} bind:value={day} /></label>
    </div>
    <div class="reps"><span id="{uid}-reps">Reps</span>
      <SegmentedControl label="Reps" value={reps} onchange={(id) => (reps = id)}
                        options={["1", "2", "3", "4", "5"].map((id) => ({ id, label: id }))} /></div>
    <Button variant="secondary" type="submit" {busy}>{busy ? "Saving…" : "Save max"}</Button>
  </form>
  <p id="{uid}-error" class="error" role="status">{error ?? ""}</p>
  {#if exercise.maxes.length}
    <ul class="typed">
      {#each exercise.maxes as m (m.id)}
        <li>
          <span class="tnum"><b>{lifted(m.load)} {m.unit} × {m.reps}</b> · {dayOf(m.date, today)}</span>
          <Button variant="quiet" {busy} aria-label="Remove {lifted(m.load)} {m.unit} × {m.reps}, {dayOf(m.date, today)}"
                  onclick={() => act(() => removeMax(m.id))}>Remove</Button>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .card { padding: var(--space-2) var(--space-5); }
  .card > :global(button) { min-height: 56px; }
  .fold + :global(button) { border-top: 1px solid var(--divider); }
  .fold[hidden] { display: none; }
  .fold { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3); padding-bottom: var(--space-4); }
  p { margin: 0; font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
  .steps { width: 100%; list-style: none; margin: 0; padding: 0; }
  .steps li { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); padding: var(--space-2) 0;
              font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .steps li + li { border-top: 1px solid var(--divider); }
  b { font-weight: 700; color: var(--ink-0); }
  .fields { display: flex; flex-wrap: wrap; gap: var(--space-3); width: 100%; }
  label { flex: 1 1 130px; min-width: 0; display: flex; flex-direction: column; gap: var(--space-1); }
  label span, .reps > span { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .reps { display: flex; flex-direction: column; gap: var(--space-1); }
  input { width: 100%; box-sizing: border-box; min-height: 48px; padding: 0 var(--space-3); border: 1px solid var(--border-control);
          border-radius: var(--r-input); background: var(--surface); font: 400 var(--fs-body) var(--font-ui); color: var(--ink-0); }
  input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .error { font-size: var(--fs-meta); color: var(--missed); }
  .error:empty { display: none; }
  .error:not(:empty) { padding-bottom: var(--space-3); }
  .typed { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--divider); }
  .typed li { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 48px;
              font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-1); }
  .typed li + li { border-top: 1px solid var(--divider); }
</style>
