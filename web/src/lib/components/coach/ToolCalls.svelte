<script>
  // A run of the coach's tool calls, in the message where it made them. One call is one quiet line; a
  // run of two or more folds into one line, "Used 3 tools", that opens to each (the way Claude's app
  // shows them). A call that is running says its label under a passing light (Shimmer); one that is
  // done settles into the label with a tick; one that failed has a mark of its own and says so to a
  // screen reader. A folded run with a failed call in it ends on a plain dash rather than the tick (the
  // mark itself is on the call, opened): the failure an answer ends on is said once, under it. While
  // the message is still being written (`live`), a folded run shows the call that is running in its
  // place. A call left running in a finished message (a stop, a failure) no longer
  // shimmers: it is drawn as ended, without a tick. A subagent's call (it has a `brief`) comes alone
  // (groupParts), and its line opens to what the coach asked and, once it is in, the report.
  import CoachMarkdown from "./CoachMarkdown.svelte";
  import Shimmer from "./Shimmer.svelte";
  import { toolsSummary } from "../../coach.js";

  let { tools = [], live = false } = $props();
  const uid = $props.id();
  let open = $state(false);

  const runningNow = (tool) => live && tool.status === "running";
  const running = $derived(tools.findLast(runningNow) ?? null);
  const failed = $derived(tools.some((t) => t.status === "error"));
  const status = (tool) => (runningNow(tool) ? "running" : tool.status === "running" ? "ended" : tool.status);
</script>

{#snippet glyph(kind)}
  <svg class="glyph {kind}" viewBox="0 0 16 16" aria-hidden="true">
    {#if kind === "done"}<path d="M3.5 8.5l3 3 6-7" />
    {:else if kind === "error"}<circle cx="8" cy="8" r="6" /><path d="M8 4.8v3.7 M8 11.2v.01" />
    {:else if kind === "running"}<circle cx="8" cy="8" r="5.5" class="ring" />
    {:else}<path d="M4 8h8" />{/if}
  </svg>
{/snippet}

{#snippet line(tool)}
  {@const kind = status(tool)}
  <span class="line {kind}">
    {@render glyph(kind)}
    <span class="label">{#if kind === "running"}<Shimmer text={tool.label} />{:else}{tool.label}{/if}{#if kind === "error"}<span
      class="sr">, failed</span>{/if}</span>
  </span>
{/snippet}

{#snippet chevron()}
  <svg class="chev" class:open viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 6.5l3.5 3.5 3.5-3.5" /></svg>
{/snippet}

<div class="tools">
  {#if tools.length === 1 && tools[0].brief}
    {@const { brief, report } = tools[0]}
    <button type="button" class="head" aria-expanded={open} aria-controls="{uid}-calls" onclick={() => (open = !open)}>
      {@render line(tools[0])}
      {@render chevron()}
    </button>
    {#if open}
      <div class="calls" id="{uid}-calls">
        <h3>What the coach asked</h3>
        <CoachMarkdown text={brief} />
        {#if report}
          <h3>Report</h3>
          <CoachMarkdown text={report} />
        {:else if !runningNow(tools[0])}
          <p>No report came back.</p>
        {/if}
      </div>
    {/if}
  {:else if tools.length === 1}
    {@render line(tools[0])}
  {:else}
    <button type="button" class="head" aria-expanded={open} aria-controls="{uid}-calls" onclick={() => (open = !open)}>
      {#if running}
        {@render glyph("running")}
        <span class="label"><Shimmer text={running.label} /></span>
      {:else}
        {@render glyph(failed ? "ended" : "done")}
        <span class="label">{toolsSummary(tools)}{#if failed}<span class="sr">, one or more failed</span>{/if}</span>
      {/if}
      {@render chevron()}
    </button>
    {#if open}
      <ul class="calls" id="{uid}-calls">
        {#each tools as tool, i (i)}<li>{@render line(tool)}</li>{/each}
      </ul>
    {/if}
  {/if}
</div>

<style>
  .tools { margin: 0 0 var(--space-3); font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); min-width: 0; }
  .line, .head { display: flex; align-items: center; gap: var(--space-2); min-width: 0; min-height: 32px; }
  .label { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .head[aria-expanded="true"] .label { white-space: normal; }
  .glyph { flex: 0 0 auto; width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.6;
           stroke-linecap: round; stroke-linejoin: round; color: var(--ink-3); }
  .glyph.done { color: var(--done); }
  .glyph.error { color: var(--missed); }
  .glyph .ring { stroke-dasharray: 2.2 2.6; }
  /* The fold: a 44 px target over a 32 px line, so the run reads as compact as a single line. */
  .head { position: relative; margin: 0; padding: 0 var(--space-2) 0 0; border: none; background: none; cursor: pointer;
          font: inherit; color: inherit; text-align: left; max-width: 100%; border-radius: var(--r-tag); }
  .head::before { content: ""; position: absolute; inset: -6px -8px; }
  .head:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (hover: hover) and (pointer: fine) { .head:hover { color: var(--ink-0); } }
  .chev { flex: 0 0 auto; width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.6;
          stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-2) var(--ease-out); }
  .chev.open { transform: rotate(180deg); }
  /* Opened: each call on its line under a hairline at the left, coming in as a section opens. */
  .calls { list-style: none; margin: var(--space-1) 0 0 7px; padding: 0 0 0 var(--space-4);
           border-left: 1px solid var(--border-2); animation: open var(--dur-2) var(--ease-out); }
  h3 { margin: var(--space-4) 0 var(--space-2); font: 600 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-0); }
  h3:first-child { margin-top: 0; }
  .calls p { margin: var(--space-4) 0 0; }
  @keyframes open { from { opacity: 0; transform: translateY(-4px); } }
</style>
