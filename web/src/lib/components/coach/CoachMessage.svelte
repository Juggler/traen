<script>
  // One message of the thread. The athlete's: their words in a soft bubble at the right, its time under
  // it. The coach's: full width on the page with no bubble, its parts in order (text as Markdown, each
  // run of tool calls as ToolCalls); while it is written (`state: "streaming"`) the words grow with a
  // caret at their end, and between a finished tool call and the next words the thinking line holds the
  // place. A finished answer ends on Copy and its time; a stopped one says "Stopped"; a failed one says
  // the coach could not answer, with Retry when it is the thread's last (`onretry`). While a failed
  // answer is retried (`retrying`) the waiting row after it stands in for it, so it says nothing more.
  // `fresh`: a message that arrived while the screen was open rises into place once, which tells the
  // eye where it went; one read from the server (on load, or paging back) is simply there.
  import CoachMarkdown from "./CoachMarkdown.svelte";
  import ToolCalls from "./ToolCalls.svelte";
  import Thinking from "./Thinking.svelte";
  import { untrack } from "svelte";
  import { groupParts, messageText, timeLabel } from "../../coach.js";

  let { message, note = null, onretry = null, retrying = false, fresh = false } = $props();
  // Whether it arrived is decided once, as it is drawn: the server's copy taking the local one's place
  // changes nothing on the screen.
  const arrived = untrack(() => fresh);

  const live = $derived(message.state === "streaming");
  const groups = $derived(groupParts(message.parts));
  const last = $derived(groups.at(-1));
  // The thinking line while the coach is between steps: nothing written yet, or a tool call ended and
  // no words after it.
  const thinking = $derived(live && (!last || (last.kind === "tools" && !last.tools.some((t) => t.status === "running"))));
  const text = $derived(messageText(message));
  const time = $derived(timeLabel(message.created_at));

  let copied = $state(false);
  let copiedTimer;
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // A browser without the clipboard API (or one that refuses it) copies through a selection.
      const area = Object.assign(document.createElement("textarea"), { value: text });
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      document.execCommand?.("copy");
      area.remove();
    }
    copied = true;
    clearTimeout(copiedTimer);
    copiedTimer = setTimeout(() => (copied = false), 1600);
  }
  $effect(() => () => clearTimeout(copiedTimer));
</script>

{#if message.role === "athlete"}
  <div class="athlete" class:fresh={arrived}>
    <div class="bubble">{text}</div>
    {#if time}<time class="time" datetime={message.created_at}>{time}</time>{/if}
  </div>
{:else}
  <article class="coach" class:fresh={arrived} aria-label="Coach" aria-busy={live ? "true" : undefined}>
    {#each groups as group (group.key)}
      {#if group.kind === "text"}
        <CoachMarkdown text={group.text} caret={live && group === last} />
      {:else}
        <ToolCalls tools={group.tools} {live} />
      {/if}
    {/each}
    {#if thinking}<Thinking {note} />{/if}
    {#if message.state === "failed" && !retrying}
      <p class="ended failed">
        <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" /><path d="M8 4.8v3.7 M8 11.2v.01" /></svg>
        <span>The coach could not answer.</span>
        {#if onretry}<button type="button" class="inline" onclick={onretry}>Retry</button>{/if}
      </p>
    {:else if message.state === "stopped"}
      <p class="ended">Stopped</p>
    {/if}
    {#if !live && message.state !== "failed" && text}
      <footer class="foot">
        <button type="button" class="copy" onclick={copy} aria-label={copied ? "Copied" : "Copy"}>
          <svg viewBox="0 0 20 20" aria-hidden="true">
            {#if copied}<path d="M5 10.5l3.2 3.2L15 7" />
            {:else}<rect x="6.5" y="6.5" width="9" height="9" rx="2" /><path d="M13.5 6.5V5.5a2 2 0 0 0-2-2h-6a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h1" />{/if}
          </svg>
        </button>
        {#if time}<time class="time" datetime={message.created_at}>{time}</time>{/if}
      </footer>
    {/if}
  </article>
{/if}

<style>
  /* The athlete's words: a bubble at the right in the soft fill, at most most of the column. */
  .athlete { display: flex; flex-direction: column; align-items: flex-end; gap: var(--space-1); margin: var(--space-5) 0 0;
             padding-left: 15%; }
  .bubble { max-width: 100%; padding: 10px var(--space-4); border-radius: var(--r-card); background: var(--surface-2);
            color: var(--ink-0); font: 400 var(--fs-body)/1.5 var(--font-ui); white-space: pre-wrap; overflow-wrap: anywhere; }
  .time { font: 500 var(--fs-caption)/1 var(--font-ui); color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .athlete .time { padding-right: var(--space-2); }
  /* The coach's words: the whole column, on the page. */
  .coach { margin: var(--space-5) 0 0; min-width: 0; }
  .ended { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); margin: var(--space-2) 0 0;
           font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); }
  .ended svg { width: 16px; height: 16px; flex: 0 0 auto; fill: none; stroke: var(--missed); stroke-width: 1.6;
               stroke-linecap: round; }
  .failed span { color: var(--ink-1); }
  /* Retry: the inline action, an underlined word, its target the full 44 px. */
  .inline { position: relative; padding: 0; border: none; background: none; cursor: pointer;
            font: 600 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-0); text-decoration: underline;
            text-underline-offset: 0.2em; }
  .inline::before { content: ""; position: absolute; inset: -12px -10px; }
  .inline:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 2px; }
  .foot { display: flex; align-items: center; gap: var(--space-1); margin: var(--space-1) 0 0 -12px; }
  .copy { display: grid; place-items: center; width: 44px; height: 44px; padding: 0; border: none; border-radius: var(--r-control);
          background: none; color: var(--ink-3); cursor: pointer; transition: transform 140ms var(--ease-out); }
  .copy svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round;
              stroke-linejoin: round; }
  .copy:active { transform: scale(0.97); }
  .copy:focus-visible { outline: 2px solid var(--accent); outline-offset: -4px; }
  @media (hover: hover) and (pointer: fine) { .copy:hover { color: var(--ink-0); background: var(--surface-2); } }
  /* A message that arrived while the screen was open rises into place, once. */
  .fresh { animation: arrive var(--dur-2) var(--ease-out); }
  @keyframes arrive { from { opacity: 0; transform: translateY(6px); } }
</style>
