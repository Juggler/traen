<script>
  // The athlete's check-ins: the daily questions their Claude schedules (create_check_in),
  // each answered in place with a 0–10 score (two rows of full-size answers), yes or no, or
  // their own words. The day's answer can be changed until the day ends; Claude reads it back
  // (list_interactions). A check-in carries no words for the scale's ends, so none are shown.
  import { tick } from "svelte";
  import { inbox, answerItem } from "../inbox.svelte.js";
  import { interactions, retryInteractions } from "../interactions.svelte.js";

  const items = $derived(inbox.items ?? []);

  // Local drafts for free-text answers, keyed by item id — typed here, sent on the
  // explicit action, never per keystroke.
  let drafts = $state({});
  const draft = (item) => drafts[item.id] ?? "";
  const setDraft = (id, v) => (drafts = { ...drafts, [id]: v });

  // Answered check-ins fold to one quiet row so the stack stays about what is still
  // waiting. This map holds explicit re-opens (or re-folds), keyed by item id; absent
  // means the default: open while unanswered, folded once answered on an earlier visit.
  // A card answered here stays open over its answer, the control just pressed where the
  // thumb left it, until the next visit folds it: folding at once collapsed the card under
  // the thumb, clipped the saved value and jumped the next card into the tapped spot (the UI
  // review of 2026-12-02). Nothing above the controls changes on an answer, so nothing moves.
  let opened = $state({});
  let answeredHere = $state({});
  const isOpen = (item) => opened[item.id] ?? (!item.answered || !!answeredHere[item.id]);
  // A card opened from its folded row is headed by the control that folds it again; a card
  // answered here keeps the head it had, so its controls do not move under the thumb.
  const foldable = (item) => item.answered && opened[item.id] === true;
  // How the answer is changed, said under it.
  const CHANGE = { scale_0_10: "tap another number to change it", bool: "tap the other to change it" };
  // The row a card is reached by once answered: the folded row, or the open card's head.
  // Each replaces the other on a toggle or an answer, so focus is handed across rather than
  // dropped to the page (the phase 4 review, P4-06).
  const focusRow = (item) =>
    document.querySelector(`[data-inbox-item="${CSS.escape(item.id)}"] :is(.foldrow, .headbtn)`)?.focus();
  async function toggleOpen(item) {
    opened = { ...opened, [item.id]: !isOpen(item) };
    await tick();
    focusRow(item);
  }

  // A Send with nothing written stays focusable and says why, once focused or pressed.
  let whyNot = $state({});
  const blank = (item) => !draft(item).trim();
  function trySend(item, value) {
    if (busy(item)) return;
    if (blank(item)) {
      whyNot = { ...whyNot, [item.id]: true };
      return;
    }
    send(item, value);
  }

  const busy = (item) => !!inbox.answering[item.id];
  const failed = (item) => inbox.errors[item.id];
  // The server's reason it refused the answer (the check-in's gates), shown as given.
  const refused = (item) => inbox.refused?.[item.id];

  // What the folded row shows for "what you said": the sent value, else just the fact
  // that it went.
  const answerSummary = (item) => (typeof item.answer === "string" && item.answer.trim() ? item.answer : "Sent");

  // What the last answer came to, for the polite status line below: the card's own line
  // under its controls is not in a live region (the phase 4 review, P4-06).
  let announced = $state("");

  async function send(item, value) {
    // The controls stay focusable while an answer is sent (aria-disabled, not disabled),
    // so a second press lands here and goes nowhere.
    if (busy(item)) return;
    // Marked before the answer goes: answerItem shows it answered at once, before the server has it,
    // and the card must not fold in between. A refused answer is unanswered again, so its card stays
    // open either way. The card stays as it is, so the pressed control keeps the focus.
    answeredHere = { ...answeredHere, [item.id]: true };
    const ok = await answerItem(item, value);
    if (ok) {
      setDraft(item.id, "");
      announced = "";
      await tick();
      announced = "Answer saved.";
    }
  }
</script>

<div aria-live="polite">
  <!-- Inside the one polite region the card keeps mounted: the last answer's result. -->
  <p class="sr" data-inbox-status>{announced}</p>
  {#if inbox.error}
    <div class="load-error">
      <p>Couldn’t load your check-ins. Try again.</p>
      <!-- Busy, not disabled, while it reads: focus stays on it; retryInteractions ignores a second press. -->
      <button type="button" aria-busy={interactions.loading ? "true" : undefined} onclick={() => retryInteractions()}>
        {interactions.loading ? "Trying again…" : "Try again"}
      </button>
    </div>
  {/if}
</div>

{#if items.length}
  <div class="stack" class:after-error={!!inbox.error}>
    {#each items as item (item.id)}
      <article
        class="card"
        data-inbox-item={item.id}
        class:done={item.answered}
        class:folded={item.answered && !isOpen(item)}
      >
        {#if item.answered && !isOpen(item)}
          <button type="button" class="foldrow" aria-expanded="false" onclick={() => toggleOpen(item)}>
            <svg class="check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
                 stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>
            <span class="foldtitle">{item.title}</span>
            <span class="foldanswer">{answerSummary(item)}</span>
            <svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
                 stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
          </button>
        {:else}
          {#if foldable(item)}
            <button type="button" class="head headbtn" aria-expanded="true" onclick={() => toggleOpen(item)}>
              <span class="kicker">Check-in</span>
              <svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
                   stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m18 15-6-6-6 6" /></svg>
            </button>
          {:else}
            <div class="head"><span class="kicker">Check-in</span></div>
          {/if}

          <h2 class="title">{item.title}</h2>
          {#if item.body}<p class="body">{item.body}</p>{/if}

          {#if item.kind === "scale_0_10"}
            <div class="scale" role="group" aria-label="{item.title} — pick 0 to 10">
              {#each Array(11) as _, n}
                <button
                  type="button"
                  class="sbtn tnum"
                  class:selected={item.answer === String(n)}
                  aria-pressed={item.answer === String(n)}
                  aria-disabled={busy(item)}
                  onclick={() => send(item, String(n))}
                >{n}</button>
              {/each}
            </div>
          {:else if item.kind === "bool"}
            <div class="row">
              <button type="button" class="opt" class:selected={item.answer === "yes"}
                      aria-pressed={item.answer === "yes"}
                      aria-disabled={busy(item)} onclick={() => send(item, "yes")}>Yes</button>
              <button type="button" class="opt" class:selected={item.answer === "no"}
                      aria-pressed={item.answer === "no"}
                      aria-disabled={busy(item)} onclick={() => send(item, "no")}>No</button>
            </div>
          {:else}
            <div class="freeform">
              <textarea
                rows="2"
                placeholder="Your answer…"
                aria-label="Your answer to: {item.title}"
                value={draft(item)}
                oninput={(e) => setDraft(item.id, e.target.value)}
              ></textarea>
              <button
                type="button"
                class="send"
                aria-disabled={busy(item) || blank(item)}
                aria-describedby={blank(item) ? `${item.id}-send-why` : undefined}
                onfocus={() => { if (blank(item)) whyNot = { ...whyNot, [item.id]: true }; }}
                onblur={() => (whyNot = { ...whyNot, [item.id]: false })}
                onclick={() => trySend(item, draft(item))}
              >{busy(item) ? "Sending…" : "Send"}</button>
            </div>
            <p class="why-not" id="{item.id}-send-why" hidden={!(whyNot[item.id] && blank(item))}>Write your answer first.</p>
          {/if}
          <!-- The saved answer, under the controls, so giving it moves nothing above them. -->
          {#if item.answered}
            <p class="sent">Answered <strong>{answerSummary(item)}</strong> · {CHANGE[item.kind] ?? "send another to change it"}</p>
          {/if}

          {#if refused(item)}
            <p class="err" role="alert">Not saved: {refused(item)}</p>
          {:else if failed(item)}
            <p class="err" role="alert">Couldn’t save that — check your connection and try again.</p>
          {/if}
        {/if}
      </article>
    {/each}
  </div>
{/if}

<style>
  .load-error { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2) var(--space-4);
    padding: var(--space-3) var(--space-4); border-radius: var(--r-card); background: var(--surface);
    box-shadow: var(--shadow-card); color: var(--ink-1); font: 400 var(--fs-ui)/1.5 var(--font-ui); }
  .load-error p { flex: 1 1 200px; margin: 0; overflow-wrap: anywhere; }
  .load-error button { min-height: 44px; padding: 0 var(--space-4); border: 1.5px solid var(--border-control);
    border-radius: var(--r-control); background: var(--surface); color: var(--ink-0);
    font: 600 var(--fs-ui) var(--font-ui); cursor: pointer; }
  .load-error button[aria-busy="true"] { cursor: progress; }
  .load-error button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* The day's check-ins: quiet cards, no rail (m003 TASK-010, UX-001). */
  .stack { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .stack.after-error { margin-top: var(--space-3); }
  .card { padding: var(--space-4) var(--space-5) var(--space-5); }
  /* Answered: the card folds to one recessed row; tap to reopen, re-read or revise. */
  .card.folded { background: var(--surface-2); box-shadow: none; padding: 0; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); margin-bottom: var(--space-2); }
  .headbtn { width: 100%; min-height: 44px; background: none; border: 0; padding: 0; cursor: pointer; }
  .headbtn:hover .kicker { color: var(--ink-0); }
  .headbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; border-radius: var(--r-tag); }
  .kicker { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .title { margin: 0 0 var(--space-1); font: 700 var(--fs-lead)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .body { margin: 0 0 var(--space-3); font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1);
          white-space: pre-wrap; overflow-wrap: anywhere; }
  .sent { margin: var(--space-3) 0 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .sent strong { color: var(--ink-1); font-weight: 600; }

  /* The folded row: check, question, what was sent, chevron. One line, 52 px. */
  .foldrow { display: flex; align-items: center; gap: var(--space-2); width: 100%; min-height: 52px;
             padding: var(--space-3) var(--space-4); background: none; border: 0; border-radius: var(--r-card);
             cursor: pointer; text-align: left; }
  .foldrow:hover .foldtitle { color: var(--ink-0); }
  .foldrow:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .foldtitle { flex: 1 1 auto; min-width: 0; font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-1);
               white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  /* The answer never shrinks below itself (a shrinking answer beside a long question was squeezed to a
     sliver, the UI review of 2026-12-02); a long written one is cut at 40 % of the row. */
  .foldanswer { flex: 0 0 auto; max-width: 40%; font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2);
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .check, .chev { width: 16px; height: 16px; flex: 0 0 auto; }
  .check { color: var(--done); }
  .chev { color: var(--ink-2); }

  /* Controls are edged in the control colour (3:1). A chosen one is marked by the accent's
     border and tint and by its words (UX-001: the accent marks a selection). */
  .opt, .sbtn { min-height: 44px; border: 1.5px solid var(--border-control); border-radius: var(--r-input);
                background: var(--surface); color: var(--ink-0); font: 600 var(--fs-ui) var(--font-ui); cursor: pointer;
                transition: background-color var(--dur-1) var(--ease), border-color var(--dur-1) var(--ease); }
  .opt:hover, .sbtn:hover { background: var(--surface-2); }
  .opt:focus-visible, .sbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* While an answer is sent the choices hold still, drawn quiet rather than faded (UX-014). */
  .opt[aria-disabled="true"], .sbtn[aria-disabled="true"] { background: var(--surface-2); color: var(--ink-3); border-color: transparent; cursor: default; }

  .row { display: flex; gap: var(--space-2); }
  .opt { flex: 1; padding: var(--space-2) var(--space-3); }
  .opt.selected, .sbtn.selected { border-color: var(--accent); background: var(--accent-chip-bg); color: var(--ink-0); }

  /* 0 to 10 on two rows of full-size answers, 0 to 5 then 6 to 10 (owner, 2026-12-02): each answer at
     least 44 x 44 px (WCAG 2.5.5), so a thumb lands on the number it means. Six columns with 8 px gaps
     take 304 px, which a card holds from a 384 px phone; below that the gaps close to 4 px, so a 375 px
     phone still gives each answer 45 px. A column stops at 64 px on a wider screen. */
  .scale { display: grid; grid-template-columns: repeat(6, minmax(0, 64px)); gap: var(--space-2); }
  .sbtn { min-width: 0; min-height: 44px; padding: 0; }
  @media (max-width: 383px) { .scale { column-gap: var(--space-1); } }

  .freeform { display: flex; gap: var(--space-2); align-items: flex-end; margin-top: var(--space-2); }
  /* 16 px minimum: any smaller and iOS Safari zooms the page on focus. */
  textarea { flex: 1; min-width: 0; min-height: 44px; resize: none; font: var(--fs-body)/1.4 var(--font-ui); color: var(--ink-0);
             background: var(--surface); border: 1.5px solid var(--border-control); border-radius: var(--r-input); padding: var(--space-2) var(--space-3); }
  textarea::placeholder { color: var(--ink-3); }
  textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  /* Subordinate to the screen's one primary action (UX-004): outlined, in ink. */
  .send { flex: 0 0 auto; min-height: 44px; padding: 0 var(--space-4); border: 1.5px solid var(--border-control);
          border-radius: var(--r-control); background: var(--surface); color: var(--ink-0);
          font: 600 var(--fs-ui) var(--font-ui); cursor: pointer; }
  /* Disabled: quiet, not faded, so its label still reads (UX-014). */
  .send[aria-disabled="true"] { background: var(--surface-2); color: var(--ink-3); border-color: transparent; cursor: default; }
  .why-not { margin: var(--space-1) 0 0; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .send:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  .err { margin: var(--space-2) 0 0; font: 500 var(--fs-small) var(--font-ui); color: var(--missed); overflow-wrap: anywhere; }
</style>
