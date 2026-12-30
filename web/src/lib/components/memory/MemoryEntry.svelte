<script>
  // One thing the coach keeps, a row wherever Memory lists it. Shut, it says its title, the start of its
  // text and a quiet line (its state and day), and the whole row is the control; open, it says everything
  // stored with it, the entries it names and those that name it as links, and its latest change. Every text
  // is as stored, set as text; `hit` is where a search found its word, in place of the text's start; `brief` is a
  // card's row, which leaves a sentence's context to the open row.
  import { measureLine } from "../../planScreen.js";
  import { entryMeta, plainWords } from "../../memoryScreen.js";
  import { routeHash } from "../../routes.js";
  import { spanLabel } from "../../dates.js";
  import { noteParagraphs } from "../../words.js";
  import CoachMarkdown from "../coach/CoachMarkdown.svelte";

  let { entry, today, open = false, brief = false, ontoggle, hit = null, name = () => null, onfollow = () => {}, mentionedIn = [], note = null } = $props();
  const ANSWERS = 7;
  let allAnswers = $state(false);

  const chat = $derived(entry.kind === "conversation");
  // A sentence kept as its title (the athlete's words, a question, the coach's note to itself) reads as text, not as
  // a heading.
  const said = $derived(["fact", "hypothesis", "ask", "wake_up", "check_in"].includes(entry.kind));
  const answers = $derived(allAnswers ? entry.answers : entry.answers.slice(0, ANSWERS));
  const day = (iso) => spanLabel(iso, iso, today);
  const links = (ids) => ids.map((id) => ({ id, name: name(id) })).filter((l) => l.name);
  const meta = $derived(entryMeta(entry, today));
</script>

{#snippet named(ids)}
  {#each links(ids) as l, i (i)}
    <a class="named" href={routeHash({ kind: "profile", sub: "memory", at: l.id })} onclick={(e) => onfollow(e, l.id)}><span>{l.name}</span></a>
  {/each}
{/snippet}

<li class="entry" class:open id="entry-{entry.id}">
  <button type="button" class="head" class:shut={!open} aria-expanded={open} aria-controls="entry-{entry.id}-all" onclick={ontoggle}>
    <span class="title" class:said>{entry.title}</span>
    <svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
  </button>
  {#if !open}
    {#if hit}
      <p class="body cut">{hit[0]}<mark>{hit[1]}</mark>{hit[2]}</p>
    {:else if entry.body && !(brief && said)}
      <p class="body cut">{plainWords(entry.body)}</p>
    {/if}
  {/if}
  {#if meta}<p class="meta tnum">{meta}</p>{/if}
  <div class="all" id="entry-{entry.id}-all" hidden={!open}>
    {#if open}
      {#if chat}
        <CoachMarkdown text={entry.body} />
      {:else if entry.body}
        {#each noteParagraphs(entry.body) as p, i (i)}<p class="body">{p}</p>{/each}
      {/if}
      <dl class="kv">
        {#each entry.fields as f, i (i)}
          {#if f.text != null}
            <dt>{f.label}</dt><dd>{f.text}</dd>
          {:else if links(f.items).length}
            <dt>{f.label}</dt><dd>{@render named(f.items)}</dd>
          {/if}
        {/each}
        {#if entry.measures.length}
          <dt>Measures</dt>
          <dd>{#each entry.measures as m, i (i)}<span class="line tnum">{measureLine(m)}</span>{/each}{#if note}<span class="line">{note}</span>{/if}</dd>
        {/if}
        {#if entry.answers.length}
          <dt>Answers</dt>
          <dd>
            {#each answers as a, i (i)}<span class="answer"><span class="tnum">{day(a.on)}</span><span>{a.text}</span></span>{/each}
            {#if entry.answers.length > ANSWERS}
              <button type="button" class="more" aria-expanded={allAnswers} onclick={() => (allAnswers = !allAnswers)}>
                {allAnswers ? "Fewer answers" : `All ${entry.answers.length} answers`}
              </button>
            {/if}
          </dd>
        {/if}
        {#if entry.activity}
          <dt>Recording</dt><dd><a class="named" href={routeHash({ kind: "activity", key: entry.activity })}><span>The race</span></a></dd>
        {/if}
        {#if links(mentionedIn).length}<dt>Named in</dt><dd>{@render named(mentionedIn)}</dd>{/if}
        {#if entry.changed}
          <dt>{entry.changed.version > 1 ? "Changed" : "Added"}</dt>
          <dd>{day(entry.changed.on)}, {entry.changed.author}{entry.changed.version > 1 ? `, version ${entry.changed.version}` : ""}{#if entry.changed.reason}<span class="line why">{entry.changed.reason}</span>{/if}</dd>
        {/if}
      </dl>
    {/if}
  </div>
</li>

<style>
  .entry { position: relative; padding: var(--space-3) 0; min-width: 0; scroll-margin-top: var(--space-3); }
  .head { display: flex; align-items: baseline; gap: var(--space-3); width: 100%; min-height: 44px;
          margin: calc(-1 * var(--space-2)) 0 calc(-1 * var(--space-1));
          padding: var(--space-2) 0; border: none; background: none; text-align: left; cursor: pointer; color: inherit;
          border-radius: var(--r-tag); }
  .head:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  /* Shut, the whole row is the control: a tap on its text or its day opens it too. */
  .head.shut::after { content: ""; position: absolute; inset: 0; }
  .title { flex: 1 1 auto; min-width: 0; font: 600 var(--fs-body)/1.35 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .title.said { font-weight: 500; }
  .head:hover .title { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  /* Shut, a long title says its first lines and a text its first two; the row opens to the whole. */
  .shut .title, .cut { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .chev { flex: 0 0 auto; align-self: center; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2;
          stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .open .chev { align-self: flex-start; transform: rotate(180deg); }
  .body { margin: var(--space-1) 0 0; max-width: 70ch; font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere;
          white-space: pre-line; }
  .body + .body { margin-top: var(--space-2); }
  .body.cut { -webkit-line-clamp: 2; line-clamp: 2; white-space: normal; }
  mark { background: none; color: var(--ink-0); font-weight: 700; }
  .meta { margin: var(--space-1) 0 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .all { padding-top: var(--space-1); }
  .all[hidden] { display: none; }

  /* Everything else stored with it: a field's name beside what it says. */
  .kv { display: grid; align-items: baseline; grid-template-columns: minmax(84px, 28%) minmax(0, 1fr); gap: var(--space-2) var(--space-3); margin: var(--space-3) 0 var(--space-1); }
  .kv dt { font: 600 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .kv dd { margin: 0; min-width: 0; font: 400 var(--fs-small)/1.5 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; white-space: pre-line; }
  .line { display: block; }
  .why { margin-top: 2px; color: var(--ink-2); }
  .answer { display: grid; grid-template-columns: 5em minmax(0, 1fr); gap: var(--space-2); }
  .answer > :first-child { color: var(--ink-2); }
  /* A link to another entry, a finger high. */
  .named { display: block; min-height: 44px; padding: 11px 0; color: var(--ink-0); text-decoration: underline;
           text-underline-offset: 3px; text-decoration-thickness: 1px; border-radius: var(--r-tag); }
  .named:first-child { margin-top: -11px; }
  .named:last-child { margin-bottom: -11px; }
  .named span { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
  .named:hover { text-decoration-thickness: 2px; }
  .named:focus-visible, .more:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .more { min-height: 44px; padding: 0; border: none; background: none; cursor: pointer; font: 600 var(--fs-small) var(--font-ui);
          color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px;
          border-radius: var(--r-tag); }
</style>
