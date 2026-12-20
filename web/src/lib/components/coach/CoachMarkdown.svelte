<script>
  // A text part of a coach message, its Markdown drawn as HTML. The HTML is coachMarkdown.js's: every
  // character of the coach's text escaped, only that file's markup added, so {@html} sets nothing the
  // coach could have written as markup. `caret`: the text is still arriving, and a soft dot pulses
  // where the next words will land (at the end of the last paragraph, item or heading).
  import { renderMarkdown } from "../../coachMarkdown.js";
  let { text = "", caret = false } = $props();

  const CARET = '<span class="caret" aria-hidden="true"></span>';
  // The last block that runs as text takes the caret inside it; a code block or a table ends on it after.
  function withCaret(html) {
    const end = /(<\/(?:p|h[3-6]|li)>)((?:<\/(?:ul|ol|li|blockquote)>)*)$/.exec(html);
    if (end) return html.slice(0, end.index) + CARET + html.slice(end.index);
    return `${html}<p>${CARET}</p>`;
  }
  const html = $derived(caret ? withCaret(renderMarkdown(text)) : renderMarkdown(text));
</script>

<div class="md">{@html html}</div>

<style>
  /* The coach's words on the page: body text, a reading measure, room between the blocks. */
  .md { font: 400 var(--fs-body)/1.6 var(--font-ui); color: var(--ink-1); overflow-wrap: break-word; min-width: 0; }
  .md > :global(:first-child) { margin-top: 0; }
  .md > :global(:last-child) { margin-bottom: 0; }
  .md :global(p) { margin: 0 0 var(--space-3); }
  .md :global(:is(h3, h4, h5, h6)) { margin: var(--space-5) 0 var(--space-2); color: var(--ink-0); line-height: 1.3; }
  .md :global(h3) { font: 700 var(--fs-lead)/1.3 var(--font-ui); }
  .md :global(:is(h4, h5, h6)) { font: 700 var(--fs-body)/1.35 var(--font-ui); }
  .md :global(strong) { font-weight: 650; color: var(--ink-0); }
  .md :global(:is(ul, ol)) { margin: 0 0 var(--space-3); padding-left: 1.5em; }
  .md :global(li) { margin: var(--space-1) 0; padding-left: 0.15em; }
  .md :global(li > :is(ul, ol)) { margin: var(--space-1) 0 0; }
  .md :global(ol) { font-variant-numeric: tabular-nums; }
  .md :global(li::marker) { color: var(--ink-2); }
  .md :global(a) { color: var(--accent-text); text-decoration: underline; text-underline-offset: 0.15em;
                   text-decoration-thickness: 1px; }
  .md :global(a:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 2px; }
  .md :global(code) { font: 400 0.85em/1.4 var(--font-mono); color: var(--ink-1); background: var(--surface-2);
                      border-radius: var(--r-tag); padding: 0.1em 0.35em; }
  .md :global(pre) { margin: 0 0 var(--space-3); padding: var(--space-3) var(--space-4); background: var(--surface-2);
                     border-radius: var(--r-inner); overflow-x: auto; }
  .md :global(pre code) { display: block; padding: 0; background: none; font-size: var(--fs-meta); line-height: 1.6;
                          white-space: pre; }
  .md :global(blockquote) { margin: 0 0 var(--space-3); padding: 0 0 0 var(--space-4); border-left: 3px solid var(--border-2);
                            color: var(--ink-2); }
  .md :global(hr) { margin: var(--space-5) 0; border: none; border-top: 1px solid var(--divider); }
  /* A table scrolls inside its own box on a narrow screen, never the page. */
  .md :global(.table) { margin: 0 0 var(--space-3); overflow-x: auto; }
  .md :global(table) { border-collapse: collapse; min-width: 100%; font: 400 var(--fs-small)/1.45 var(--font-ui);
                       font-variant-numeric: tabular-nums; }
  .md :global(:is(th, td)) { padding: var(--space-2) var(--space-3); text-align: left; vertical-align: top;
                             border-bottom: 1px solid var(--divider); }
  .md :global(:is(th, td):first-child) { padding-left: 0; }
  .md :global(:is(th, td):last-child) { padding-right: 0; }
  /* A column set to the right or the centre holds figures: they keep to one line. */
  .md :global(:is(th, td)[style*="right"]), .md :global(:is(th, td)[style*="center"]) { white-space: nowrap; }
  .md :global(th) { font-weight: 600; color: var(--ink-0); border-bottom-color: var(--border-2); white-space: nowrap; }
  .md :global(tbody tr:last-child td) { border-bottom: none; }
  /* The caret: a dot at the end of the words while they arrive, its pulse opacity alone. */
  .md :global(.caret) { display: inline-block; width: 0.55em; height: 0.55em; margin-left: 0.2em; border-radius: 50%;
                        background: var(--ink-1); vertical-align: 0.05em; animation: caret 1s var(--ease) infinite alternate; }
  @keyframes caret { from { opacity: 1; } to { opacity: 0.25; } }
</style>
