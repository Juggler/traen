<script>
  // What the coach made of a done session (roadmap idea 5), under the purpose it is read against. The coach's word
  // leads, then why, then what follows for the next one like it, then what came in after it was written. The facts of
  // the key part, warm-up and cool-down left out, open with a tap; they are today's, which a later recording may have
  // changed since the coach wrote, so their title does not call them the coach's. A session nobody has assessed draws
  // nothing: the facts are written for the coach, and the screen shows each effort against its target already (the
  // owner, 2026-12-30).
  //
  // Read apart from the page (`loadAssessment`): both turn on the athlete's comments, so a note sent from this
  // screen asks for them again (`notes`). Nothing is drawn while it loads. The athlete's own record is on this
  // screen already, so its effort and its logged sets are not repeated here.
  import { fmtDate } from "../dates.js";
  import { pagePayload } from "../pageRead.svelte.js";
  import { loadAssessment } from "../pages.js";
  import Fold from "./Fold.svelte";
  import Parts from "./Parts.svelte";

  let { id, notes = 0, refreshVersion = 0 } = $props();
  const uid = $props.id();
  const page = pagePayload({ key: () => id, load: loadAssessment, refresh: () => `${refreshVersion}/${notes}`,
                             missing: (e) => e.status === 404, keepError: true });

  const view = $derived(page.key === id ? page.data?.assessment ?? null : null);
  const facts = $derived(page.key === id ? page.data?.key_part ?? null : null);
  const rows = $derived(facts ? [
    ["Work", facts.work], ["Early to late", facts.held], ["Recoveries", facts.recoveries ? [facts.recoveries] : []],
    ["Not known", facts.not_observed],
  ].filter(([, lines]) => lines.length) : []);
  let open = $state(false);
</script>

{#if view}
  <div class="judged" role="group" aria-labelledby="{uid}-coach">
    <h3 class="label" id="{uid}-coach">Your coach’s assessment</h3>
    <p class="outcome">{view.outcome}</p>
    <p class="text">{view.why}</p>
    <p class="text"><span class="lead">Next time: {view.next}.</span>{#if view.next_note}{" "}{view.next_note}{/if}</p>
    <p class="meta"><Parts parts={[fmtDate(view.on), view.came_in_since.length ? `New since then: ${view.came_in_since.join(", ")}` : null]} /></p>
    {#if rows.length}
      <div>
        <Fold {open} controls="{uid}-facts" ontoggle={() => (open = !open)}>The key part in figures</Fold>
        <div id="{uid}-facts" hidden={!open}>
          <dl class="facts">
            {#each rows as [name, lines] (name)}
              <div><dt>{name}</dt><dd>{#each lines as line, i (i)}<p>{line}</p>{/each}</dd></div>
            {/each}
          </dl>
        </div>
      </div>
    {/if}
  </div>
{/if}
{#if page.error}
  <p class="meta failed" role="status">
    What your coach made of it could not be loaded.
    <button type="button" class="again" onclick={page.retry} aria-disabled={page.loading}>Try again</button>
  </p>
{/if}

<style>
  /* A part of the purpose's section, under an inset hairline (DESIGN.md, principle 1). */
  .judged { display: flex; flex-direction: column; gap: var(--space-2); padding-top: var(--space-3); min-width: 0;
          border-top: 1px solid var(--divider); }
  .label { margin: 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .outcome { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .text { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; text-wrap: pretty; }
  .lead { font-weight: 600; }
  .meta { margin: 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .facts { margin: 0; display: flex; flex-direction: column; gap: var(--space-3); container-type: inline-size; }
  .facts > div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .facts dt { font: 600 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .facts dd { margin: 0; display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  .facts p { margin: 0; font: 400 var(--fs-ui)/1.5 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-1);
             overflow-wrap: anywhere; }
  .failed { display: flex; flex-wrap: wrap; align-items: center; column-gap: var(--space-2); }
  .again { min-height: 44px; padding: 0; background: none; border: none; cursor: pointer; font: 600 var(--fs-ui) var(--font-ui);
           color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .again:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
</style>
