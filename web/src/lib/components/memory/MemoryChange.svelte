<script>
  // One change to what the coach keeps: its day and author, the entry, the reason in three lines and the
  // fields it changed. It opens to the whole reason, each field before and after, and the entry itself.
  import { changeWhen } from "../../memoryScreen.js";
  import { routeHash } from "../../routes.js";
  import { inSentence } from "../../words.js";
  let { change, id, today, open = false, ontoggle } = $props();
</script>

<li class="chg">
  <span class="when">{changeWhen(change, today)}</span>
  <button type="button" class="head" class:shut={!open} aria-expanded={open} aria-controls={id} onclick={ontoggle}>
    <span class="title">{change.label}</span>
    <svg class="chev" class:open viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
  </button>
  <div {id}>
    {#if change.reason}<p class="body" class:cut={!open}>{change.reason}</p>{/if}
    {#if open}
      {#if change.fields.length}
        <dl class="diff">
          {#each change.fields as f, i (i)}
            <dt>{f.field}</dt>
            <dd><span class="was"><span class="sr">{"Before: "}</span>{f.before ?? "Not stated"}</span>
                <span class="is"><span class="sr">{"After: "}</span>{f.after ?? "Not stated"}</span></dd>
          {/each}
        </dl>
      {/if}
      <a class="to" href={routeHash({ kind: "profile", sub: "memory", at: change.item_id })}>As it stands now</a>
    {:else if change.fields.length}
      <p class="sub">Changed: {change.fields.map((f) => inSentence(f.field)).join(", ")}</p>
    {/if}
  </div>
</li>

<style>
  .chg { position: relative; padding: var(--space-3) 0; min-width: 0; }
  .when { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .head { display: flex; align-items: baseline; gap: var(--space-3); width: 100%; min-height: 44px;
          margin: calc(-1 * var(--space-2)) 0 calc(-1 * var(--space-1));
          padding: var(--space-2) 0; border: none; background: none; text-align: left; cursor: pointer; color: inherit;
          border-radius: var(--r-tag); }
  .head:hover .title { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .head:focus-visible, .to:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .head.shut::after { content: ""; position: absolute; inset: 0; }
  .title { flex: 1 1 auto; min-width: 0; font: 600 var(--fs-body)/1.35 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .shut .title, .cut { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .chev { flex: 0 0 auto; align-self: center; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2;
          stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .chev.open { transform: rotate(180deg); }
  .body { margin: var(--space-1) 0 0; font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .sub { margin: var(--space-1) 0 0; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .diff { display: grid; grid-template-columns: minmax(84px, 28%) minmax(0, 1fr); gap: var(--space-2) var(--space-3); margin: var(--space-3) 0 0;
          font: 400 var(--fs-small)/1.5 var(--font-ui); }
  .diff dt { color: var(--ink-2); font: 600 var(--fs-meta)/1.5 var(--font-ui); overflow-wrap: anywhere; }
  .diff dd { margin: 0; display: flex; flex-direction: column; gap: 2px; min-width: 0; overflow-wrap: anywhere; white-space: pre-line; }
  .was { color: var(--ink-2); text-decoration: line-through; text-decoration-thickness: 1px; }
  .is { color: var(--ink-0); }
  .to { display: inline-flex; align-items: center; min-height: 44px; font: 600 var(--fs-small) var(--font-ui); color: var(--ink-0);
        text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; border-radius: var(--r-tag); }
</style>
