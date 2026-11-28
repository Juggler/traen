<script>
  import { onMount } from "svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import { failureLine } from "../api.js";
  import { fmtDate, localToday } from "../dates.js";
  import { count } from "../words.js";
  import {
    loadSuggestions,
    submitSuggestion,
    loadDraft,
    saveDraft,
    clearDraft,
  } from "../suggestions.svelte.js";

  let { onback } = $props();

  const KINDS = [
    { id: "idea", label: "Idea" },
    { id: "bug", label: "Bug" },
    { id: "other", label: "Other" },
  ];

  // Restore a saved draft synchronously at init (client-only SPA), so the box is
  // never briefly empty and the draft-saving effect below can't wipe it on mount.
  const _draft = loadDraft() ?? { body: "", kind: "idea" };
  let body = $state(_draft.body);
  let kind = $state(_draft.kind);
  let busy = $state(false);
  let sent = $state(false);
  let error = $state(null);
  let items = $state(null); // null = loading, [] = empty
  let ta = $state(null); // the textarea element (for auto-grow)

  const charCount = $derived(body.trim().length);

  onMount(() => {
    loadSuggestions()
      .then((list) => (items = list))
      .catch(() => (items = [])); // history is a nicety — never block the form on it
  });

  // Persist the draft on every change so tabbing away / navigating / reloading
  // keeps the text. Clearing the box clears the draft (handled inside saveDraft).
  $effect(() => {
    saveDraft(body, kind);
  });

  // Grow the textarea to fit its content (re-run whenever the body changes,
  // including when a saved draft is restored on mount).
  $effect(() => {
    body; // track
    if (ta) {
      ta.style.height = "auto";
      ta.style.height = ta.scrollHeight + "px";
    }
  });

  async function submit() {
    const text = body.trim();
    if (!text || busy) return;
    busy = true;
    error = null;
    try {
      const saved = await submitSuggestion(text, kind);
      // Taken but its answer unread (no row): the list is read again.
      items = saved.id === undefined ? await loadSuggestions().catch(() => items)
        : [saved, ...(items ?? [])];
      body = "";
      kind = "idea";
      clearDraft();
      sent = true;
      setTimeout(() => (sent = false), 4000);
    } catch (e) {
      error = `Couldn’t send. ${failureLine(e)}`;
    } finally {
      busy = false;
    }
  }

  function onkeydown(e) {
    // ⌘/Ctrl + Enter sends, so a long note can still be fired off from the keyboard.
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      submit();
    }
  }

  const kindLabel = (k) => KINDS.find((x) => x.id === k)?.label ?? "Other";
  // A suggestion's stamp is an instant: it reads on the viewer's own calendar day.
  const stampDay = (iso) => {
    const at = new Date(iso ?? "");
    return Number.isNaN(at.getTime()) ? "" : fmtDate(localToday(at), { year: true });
  };
</script>

<div class="page">
  <button class="back" onclick={() => onback?.()}>← Profile</button>

  <header class="intro">
    <span class="cap">Submit a suggestion</span>
    <!-- The top bar holds the screen's h1. -->
    <h2 class="h">Found a bug, or have an idea?</h2>
    <p class="serif lede">
      Tell us what's broken or what would make Traen better. It goes straight to the people building the app.
      Write as much as you like — plain text, no screenshots needed.
    </p>
  </header>

  <div class="card composer">
    <div class="kinds" role="group" aria-label="What kind of feedback is this?">
      {#each KINDS as k (k.id)}
        <button
          class="kind"
          class:on={kind === k.id}
          aria-pressed={kind === k.id}
          onclick={() => (kind = k.id)}
        >{k.label}</button>
      {/each}
    </div>

    <textarea
      bind:this={ta}
      bind:value={body}
      {onkeydown}
      rows="5"
      placeholder="e.g. The week strip doesn't update after I mark a session done — I have to refresh."
      aria-label="Your suggestion"
    ></textarea>

    <div class="composerfoot">
      <span class="draftnote" aria-live="polite">
        {#if body.trim()}
          <span class="dot"></span>Saved on this device — it won't disappear if you leave.
        {:else}
          No files or length limit. ⌘/Ctrl + Enter to send.
        {/if}
      </span>
      {#if charCount > 0}<span class="count tnum">{count(charCount, "char")}</span>{/if}
    </div>

    {#if error}<p class="msg err" aria-live="assertive">{error}</p>{/if}
    {#if sent}
      <p class="msg ok" aria-live="polite">✓ Sent — thank you. Feel free to add another.</p>
    {/if}

    <!-- Focusable while there is nothing to send or it is sending (aria-disabled, aria-busy), so a
         keyboard keeps its place; submit() ignores the press. -->
    <button class="send" onclick={submit} aria-disabled={charCount ? undefined : "true"}
            aria-busy={busy ? "true" : undefined}>
      {busy ? "Sending…" : "Send suggestion"}
    </button>
  </div>

  <section class="recent">
    <SectionHeader title="Your recent suggestions" />
    {#if items === null}
      <p class="hint serif">Loading…</p>
    {:else if items.length === 0}
      <p class="hint serif">Nothing yet — anything you send will show up here.</p>
    {:else}
      <ul class="list">
        {#each items as s (s.id)}
          <li class="item">
            <div class="itemhead">
              <span class="badge {s.kind}">{kindLabel(s.kind)}</span>
              <span class="stamp tnum">{stampDay(s.created_at)}</span>
            </div>
            <p class="itembody serif">{s.body}</p>
          </li>
        {/each}
      </ul>
    {/if}
  </section>
</div>

<style>
  /* width: 100% pins this flex-item page root to its container; an auto cross-margin
     otherwise fit-content-sizes it and a wide descendant overflows the viewport on
     WebKit (see Today.svelte .page for the full rationale). */
  .page { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
  .back { align-self: flex-start; min-height: 44px; background: none; border: none; padding: 0 var(--space-2) 0 0; cursor: pointer;
          font: 600 12px var(--font-ui); letter-spacing: 0.04em; color: var(--ink-2); }
  .back:hover { color: var(--accent-text); }
  .back:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 6px; }

  .intro { display: flex; flex-direction: column; gap: 6px; }
  .h { font: 700 22px var(--font-ui); letter-spacing: -0.01em; color: var(--ink-0); margin: 2px 0 0; line-height: 1.25; }
  .lede { margin: 0; max-width: 54ch; color: var(--ink-2); font-size: 14px; line-height: 1.55; }

  .card { padding: 16px; }
  .composer { display: flex; flex-direction: column; gap: 12px; }

  /* category segmented control */
  .kinds { display: flex; gap: 6px; }
  .kind { flex: 1; min-height: 44px; padding: 0 10px; background: var(--surface-2); border: 1px solid var(--border-2);
          border-radius: 9px; font: 600 12px var(--font-ui); color: var(--ink-2); cursor: pointer; }
  .kind:hover { color: var(--ink-0); }
  .kind.on { background: var(--accent-chip-bg); border-color: color-mix(in srgb, var(--accent) 45%, transparent); color: var(--accent-text); }
  .kind:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }

  textarea {
    width: 100%; box-sizing: border-box; resize: none; min-height: 128px; overflow: hidden;
    font: 15px/1.6 var(--font-ui); color: var(--ink-1);
    background: var(--surface-2); border: 1px solid var(--border-2); border-radius: 12px; padding: 13px;
  }
  textarea::placeholder { color: var(--ink-3); }
  textarea:focus-visible { outline: none; border-color: var(--accent); }

  .composerfoot { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 16px; }
  .draftnote { display: inline-flex; align-items: center; gap: 6px; font: 500 11.5px var(--font-ui); color: var(--ink-3); }
  .draftnote .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--done); flex: 0 0 auto; }
  .count { font: 500 11px var(--font-mono); color: var(--ink-3); flex: 0 0 auto; }

  .msg { margin: 0; font: 500 13px var(--font-ui); line-height: 1.45; border-radius: 9px; padding: 9px 12px; }
  .msg.err { color: var(--missed); background: var(--missed-soft); }
  .msg.ok { color: var(--done-ink); background: var(--done-soft); }

  .send {
    align-self: stretch; background: var(--accent-text); color: var(--on-accent); border: none; border-radius: 10px;
    min-height: 44px; padding: 12px 20px; font: 600 14px var(--font-ui); cursor: pointer;
  }
  .send:hover:not([aria-disabled="true"]) { background: var(--accent-text-press); }
  /* Nothing to send yet: quiet, never faded, so its label still reads. */
  .send[aria-disabled="true"] { background: var(--surface-2); color: var(--ink-3); border: 1.5px dashed var(--border-control); cursor: default; }
  .send[aria-busy="true"] { cursor: progress; }
  .send:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  .recent { display: flex; flex-direction: column; gap: 10px; }
  .hint { margin: 0; color: var(--ink-3); font-size: 13px; }
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .item { background: var(--surface); border: 1px solid var(--border-1); border-radius: 10px; padding: 12px 14px; }
  .itemhead { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
  .badge { font: 600 var(--fs-meta)/1.4 var(--font-ui); border-radius: var(--r-chip); padding: 2px var(--space-2); }
  .badge.idea { color: var(--accent-text); background: var(--accent-chip-bg); }
  .badge.bug { color: var(--warn); background: var(--warn-soft); }
  .badge.other { color: var(--ink-2); background: var(--surface-2); }
  .stamp { font: 500 11px var(--font-ui); color: var(--ink-3); margin-left: auto; }
  .itembody { margin: 0; color: var(--ink-1); font-size: 13.5px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; }

  @media (min-width: 721px) {
    .send { align-self: flex-end; min-width: 200px; }
  }
</style>
