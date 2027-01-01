<script>
  // Memory (`#/profile/memory`): everything the coaching Claudes keep about the athlete, theirs to read
  // (DESIGN.md, "Memory"). The overview is one search over all of it and a card for each group of the coach's own
  // work and the athlete's words with its first rows: what the athlete has on their Profile, and the Plan's rules, are
  // named there only for what no longer counts. A group's page lists the whole of it, what no longer counts folded
  // under what does; an entry's address opens its group at that entry. Read-only: a correction goes to the coach, in a
  // chat, and what is the athlete's own is changed on the Profile.
  import { tick, untrack } from "svelte";
  import { MediaQuery } from "svelte/reactivity";
  import { contentRendered } from "../../navigationTiming.js";
  import { pagePayload } from "../../pageRead.svelte.js";
  import { loadMemory } from "../../pages.js";
  import { routeHash } from "../../routes.js";
  import {
    CHANGES, ENDED, columns, countsLine, found, grouped, mentionedIn, pageAt, rowLines, searchWords, snippet,
  } from "../../memoryScreen.js";
  import { count } from "../../words.js";
  import Fold from "../Fold.svelte";
  import LoadError from "../LoadError.svelte";
  import Skeleton from "../Skeleton.svelte";
  import MemoryChange from "./MemoryChange.svelte";
  import MemoryEntry from "./MemoryEntry.svelte";

  let { at = null, refreshVersion = 0, onread = () => {} } = $props();
  // The rows a card shows of its group.
  const SHOWN = 3;
  const page = pagePayload({
    load: (_, signal) => loadMemory(signal), refresh: () => refreshVersion, onread: (p) => onread(p),
  });
  const wide = new MediaQuery("(min-width: 900px)");
  let query = $state("");
  // What the athlete opened, by entry, change or fold: kept while they move about in Memory.
  let open = $state({});

  const data = $derived(page.data);
  const entries = $derived(data?.entries ?? []);
  const groups = $derived(grouped(entries));
  const names = $derived(new Map(entries.map((e) => [e.id, e.title])));
  const naming = $derived(mentionedIn(entries));
  const shown = $derived(pageAt(at, entries));
  const group = $derived(shown ? groups.find((g) => g.id === shown.group) : null);
  const words = $derived(searchWords(query));
  const hits = $derived(words.length ? grouped(found(entries, words)) : []);
  const nHits = $derived(hits.reduce((n, g) => n + g.inUse.length + g.past.length, 0));
  const pastKey = (g) => `past:${g.id}`;
  const changeKey = (c, i) => `${c.item_id}|${c.on}|${data.changes.length - i}`;
  const changeLines = (c) => 3 + Math.min(3, Math.ceil(c.reason.length / 60));

  const toGroup = (id) => routeHash({ kind: "profile", sub: "memory", at: id });
  // What a card's link says is behind it; null when the card shows it all.
  function rest(g) {
    const past = g.past.length ? `${g.past.length} no longer in use` : null;
    if (g.inUse.length > SHOWN) return past ? `All ${g.inUse.length}, and ${past}` : `All ${g.inUse.length}`;
    return past && (g.inUse.length ? `And ${past}` : past);
  }
  const ended = $derived(groups.filter((g) => g.elsewhere && g.past.length));
  const cards = $derived(columns(
    [...groups.filter((g) => !g.elsewhere), ...(data?.changes.length ? [CHANGES] : []), ...(ended.length ? [ENDED] : [])],
    (g) => 4 + (g.id === CHANGES.id ? data.changes.slice(0, SHOWN).reduce((n, c) => n + changeLines(c), 0)
      : g.id === ENDED.id ? 2 * ended.length
        : g.inUse.slice(0, SHOWN).reduce((n, e) => n + rowLines(e), 0)), wide.current));

  $effect(() => { if (data) contentRendered("memory", !page.loading && !page.error); });
  // An entry's row opened, scrolled to and focused, the fold over it open.
  async function land(id, scrolled = () => false) {
    open[id] = true;
    if (group?.past.some((e) => e.id === id)) open[pastKey(group)] = true;
    await tick();
    if (scrolled()) return;
    const row = document.getElementById(`entry-${id}`);
    row?.scrollIntoView?.({ block: "start" });
    row?.querySelector("button")?.focus({ preventScroll: true });
  }
  // An entry's address lands on it, once: a later read of the same page leaves the rows as the athlete has them.
  // After the screen's own arrival (App's scroll memory), and not on a way Back, which has set the page where it
  // was left.
  const entryAt = $derived(shown?.entry ?? null);
  $effect(() => {
    const id = entryAt;
    if (id) untrack(() => land(id, () => window.scrollY || document.querySelector("main.content")?.scrollTop));
  });
  // A link to the address already open would change nothing: it lands on the row again.
  function follow(event, id) {
    if (id !== entryAt) return;
    event.preventDefault();
    land(id);
  }
</script>

{#snippet rows(list, { matched = false, brief = false } = {})}
  <ul class="rows">
    {#each list as e (e.id)}
      <MemoryEntry entry={e} today={data.today} open={!!open[e.id]} {brief} ontoggle={() => (open[e.id] = !open[e.id])}
                   hit={matched ? snippet(e, words) : null} name={(id) => names.get(id)} onfollow={follow}
                   mentionedIn={naming.get(e.id)} note={data.thresholds_note} />
    {/each}
  </ul>
{/snippet}

{#snippet changeRows(list, from = 0)}
  <ul class="rows">
    {#each list as c, i (changeKey(c, from + i))}
      <MemoryChange change={c} id="change-{from + i}" today={data.today} open={!!open[changeKey(c, from + i)]}
                    ontoggle={() => (open[changeKey(c, from + i)] = !open[changeKey(c, from + i)])} />
    {/each}
  </ul>
{/snippet}

<!-- A card's way on, or a row of a card that only leads on. -->
{#snippet onward(g, says, named = says, onclick = undefined)}
  <a class="more" href={toGroup(g.id)} aria-label="{g.label}: {named}" {onclick}>
    <span>{says}</span><svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
  </a>
{/snippet}

{#snippet board(list)}
  <div class="board" class:two={wide.current}>
    {#each columns(list, rowLines, wide.current) as col, i (i)}<div class="card">{@render rows(col)}</div>{/each}
  </div>
{/snippet}

{#if page.error}
  <LoadError what="Memory" error={page.error} onretry={page.retry} retrying={page.loading} />
{/if}
{#if !data}
  {#if !page.error}<Skeleton />{/if}
{:else if shown?.group === CHANGES.id}
  {@const list = data.changes.map((c, i) => ({ c, i }))}
  <div class="page">
    <h2 class="gtitle">{CHANGES.label}</h2>
    <div class="board" class:two={wide.current}>
      {#each columns(list, ({ c }) => changeLines(c), wide.current) as col, n (n)}
        <div class="card">{@render changeRows(col.map(({ c }) => c), col[0]?.i)}</div>
      {/each}
    </div>
    {#if data.changes_total > data.changes.length}<p class="cap">The latest {data.changes.length} of {data.changes_total} changes.</p>{/if}
  </div>
{:else if group}
  <div class="page">
    <h2 class="gtitle">{group.label}</h2>
    {#if group.inUse.length}{@render board(group.inUse)}{/if}
    {#if group.past.length}
      {@const all = !!open[pastKey(group)] || !group.inUse.length}
      {#if group.inUse.length}
        <Fold open={all} controls="memory-past" ontoggle={() => (open[pastKey(group)] = !all)}>No longer in use ({group.past.length})</Fold>
      {:else}
        <p class="cap">No longer in use</p>
      {/if}
      <div id="memory-past" hidden={!all}>{#if all}{@render board(group.past)}{/if}</div>
    {/if}
  </div>
{:else}
  <div class="page">
    {#if !entries.length}
      <section class="card first">
        <h2>Nothing remembered yet</h2>
        <p class="lede">What you tell your coach, its notes and its reviews show here once it writes them.</p>
      </section>
    {:else}
      <div class="find">
        <input type="search" bind:value={query} placeholder="Search everything" aria-label="Search everything your coach remembers"
               autocomplete="off" enterkeyhint="search" />
        <p class="cap tnum" role="status">{words.length ? count(nHits, "match", "matches") : countsLine(entries)}</p>
      </div>
      {#if words.length}
        {#each hits as g (g.id)}
          <section class="card" aria-labelledby="hits-{g.id}">
            <h2 id="hits-{g.id}">{g.label}</h2>
            {@render rows([...g.inUse, ...g.past], { matched: true })}
          </section>
        {/each}
      {:else}
        <div class="board" class:two={wide.current}>
          {#each cards as col, i (i)}
            <div class="stack">
              {#each col as g (g.id)}
                <section class="card" aria-labelledby="group-{g.id}">
                  <h2 id="group-{g.id}">{g.label}</h2>
                  {#if g.id === CHANGES.id}
                    {@render changeRows(data.changes.slice(0, SHOWN))}
                    {#if data.changes_total > SHOWN}{@render onward(g, `All ${data.changes_total}`)}{/if}
                  {:else if g.id === ENDED.id}
                    {#each ended as e (e.id)}
                      {@render onward(e, `${e.label} (${e.past.length})`, `${e.past.length} no longer in use`, () => (open[pastKey(e)] = true))}
                    {/each}
                  {:else}
                    {@const more = rest(g)}
                    {#if g.inUse.length}{@render rows(g.inUse.slice(0, SHOWN), { brief: true })}{/if}
                    {#if more}{@render onward(g, more)}{/if}
                  {/if}
                </section>
              {/each}
            </div>
          {/each}
        </div>
      {/if}
    {/if}
  </div>
{/if}

<style>
  .page { width: 100%; max-width: 1040px; margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  .board, .stack { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  .board.two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-5); align-items: start; }
  .card { min-width: 0; padding: var(--space-3) var(--space-5); }
  h2 { margin: var(--space-1) 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  /* A group's page names itself over its cards, where the bar above holds the way back. */
  .gtitle { margin: 0; font: 800 var(--fs-title)/1.1 var(--font-display); font-stretch: var(--display-stretch); }
  .lede { margin: 0 0 var(--space-1); font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
  .rows { list-style: none; margin: 0; padding: 0; }
  .rows > :global(li + li) { border-top: 1px solid var(--divider); }
  .cap { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .find { display: flex; flex-direction: column; gap: var(--space-2); }
  /* 16 px of type or more, so a phone does not zoom into the field. */
  input { width: 100%; box-sizing: border-box; min-height: 48px; padding: 0 var(--space-4); border: 1px solid var(--border-2);
          border-radius: var(--r-control); background: var(--surface); font: 400 16px var(--font-ui); color: var(--ink-0); }
  input::placeholder { color: var(--ink-2); }
  input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .more { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px;
          border-top: 1px solid var(--divider); font: 600 var(--fs-small) var(--font-ui); color: var(--ink-0); text-decoration: none; }
  h2 + .more { border-top: none; }
  .more:hover span { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .more:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .chev { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
