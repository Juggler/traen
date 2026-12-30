<script module>
  // The account the store last read for: another one signing in to this tab starts the thread afresh.
  let account = null;
</script>

<script>
  // The Coach screen (#/coach): the athlete's one thread with their coach (DESIGN.md, "Coach").
  //
  // One scroller holds the thread and, pinned at its foot, the dock: the composer and what stands over it
  // (the way back to the latest message, a notice, "Reconnecting"). The scroller's edges are the top
  // bar's (both take the scrollbar's gutter on both sides), so on a desktop the column of messages lines
  // up with the title; on a phone the screen is the window's height, the tab bar under it, and the
  // keyboard's when it is up (keyboard.svelte.js).
  //
  // A new conversation: an hour or more after the last message (coach.js, `conversationStart`), what came
  // before is folded under one quiet row, so the screen opens as a fresh start; the row opens it again,
  // and it stays open until the athlete comes back after an hour in which neither they nor the coach
  // wrote and nothing was opened.
  //
  // Following the answer: while the reader is at the end, the end is kept in view as the words arrive
  // and the composer grows; once they scroll up they are left where they are, and a round button takes
  // them back. Near the top the page before loads, and the reader's place is kept as it lands above.
  //
  // For a screen reader the list is a log whose own changes are not read out, since a streaming answer
  // would be read again at every word; instead each answer is read once, when it is finished, from a
  // polite live region of its own.
  import { tick, untrack } from "svelte";
  import { auth } from "../../auth.svelte.js";
  import { coach } from "../../coachStore.svelte.js";
  import { NEW_CONVERSATION_MS, conversationStart, dayLabel, isActive, messageText, threadRows, timeLabel }
    from "../../coach.js";
  import { renderMarkdown } from "../../coachMarkdown.js";
  import { contentRendered } from "../../navigationTiming.js";
  import Skeleton from "../Skeleton.svelte";
  import LoadError from "../LoadError.svelte";
  import CoachMessage from "./CoachMessage.svelte";
  import Thinking from "./Thinking.svelte";
  import Composer from "./Composer.svelte";

  const { thread, view } = coach;
  // Within this of the end, the reader is at the end.
  const AT_END_PX = 48;
  // Nearer the top than this, the page before loads.
  const OLDER_PX = 400;

  let scroller = $state(null);
  let column = $state(null);
  let atEnd = $state(true);
  let settled = $state(false); // the first page is drawn: what comes after it arrives
  let follow = true; // keep the end in view as the thread grows
  let touching = false;
  let lastTop = 0;
  let now = $state(new Date());
  let opened = $state(Date.now()); // when the athlete last came to the screen

  const busy = $derived(coach.busy());
  const start = $derived(conversationStart(thread.messages, opened, { live: isActive(thread.turn) }));
  // The earlier conversation the athlete opened stays open as long as the store keeps the thread.
  const openedThrough = $derived(view.unfolded ? thread.messages.findIndex((m) => m.id === view.unfolded.through) : -1);
  const folded = $derived(start > 0 && openedThrough < start - 1 ? start : 0);
  const lastFolded = $derived(folded ? thread.messages[folded - 1] : null);
  let looksOpen = $state({}); // the quiet looks whose answer the athlete opened, by id
  const rows = $derived(threadRows(thread, { now, sending: view.sending, from: folded, looksOpen }));
  const lastMessage = $derived(thread.messages.at(-1) ?? null);
  const empty = $derived(view.status === "ready" && rows.length === 0);
  const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;

  const retrying = (m) => m.state === "failed" && isActive(thread.turn) && thread.turn.id === m.turn_id;
  const retryFor = (m) => (m.state === "failed" && m === lastMessage && !busy && m.turn_id
    ? () => coach.retry(m.turn_id) : null);

  // ── Opening, leaving, and the tab going to the background ──────────────────
  async function open() {
    const ok = await coach.load();
    if (!ok) return;
    returned();
    coach.connect();
    if (!settled) {
      await tick();
      toEnd();
      settled = true;
      contentRendered("coach");
      fillScreen();
    }
  }
  $effect(() => {
    const version = auth.version;
    untrack(() => {
      if (account !== null && account !== version) coach.reset();
      account = version;
      void open();
    });
    return () => coach.disconnect();
  });
  $effect(() => {
    const onVisibility = () => {
      if (document.visibilityState === "hidden") coach.disconnect();
      else void open();
    };
    const onOnline = () => coach.reconnectNow();
    const onFocus = () => { if (view.status === "ready") returned(); };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onOnline);
    window.addEventListener("focus", onFocus);
    // "Today" and "Yesterday" move on at midnight.
    const clock = setInterval(() => (now = new Date()), 60_000);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("focus", onFocus);
      clearInterval(clock);
    };
  });

  // ── Scrolling ─────────────────────────────────────────────────────────────
  const distance = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
  function toEnd(smooth = false) {
    if (!scroller) return;
    follow = true;
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: smooth && !reduced() ? "smooth" : "instant" });
    atEnd = true;
  }
  function onscroll() {
    const top = scroller.scrollTop;
    const d = distance();
    if (top < lastTop - 1 && d > AT_END_PX) follow = false; // the reader moved up
    else if (d <= AT_END_PX) follow = true;
    atEnd = d <= AT_END_PX;
    lastTop = top;
    if (settled && top < OLDER_PX) void older();
  }
  // A wheel turned up says it before the scroll does, and a finger on the thread holds it, so a growing
  // answer never pulls against the reader. Passive: they only listen.
  $effect(() => {
    if (!scroller) return;
    const el = scroller;
    const wheel = (event) => { if (event.deltaY < 0) follow = false; };
    const down = () => { touching = true; };
    const up = () => { touching = false; };
    el.addEventListener("wheel", wheel, { passive: true });
    el.addEventListener("touchstart", down, { passive: true });
    el.addEventListener("touchend", up, { passive: true });
    el.addEventListener("touchcancel", up, { passive: true });
    return () => {
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("touchstart", down);
      el.removeEventListener("touchend", up);
      el.removeEventListener("touchcancel", up);
    };
  });
  // While the thread grows (the answer arrives, the composer grows, a page lands) the end stays in view.
  $effect(() => {
    if (!column || !scroller) return;
    const observer = new ResizeObserver(() => {
      if (follow && !touching) toEnd();
      else atEnd = distance() <= AT_END_PX;
    });
    observer.observe(column);
    return () => observer.disconnect();
  });

  /** The page before the oldest, landing above the reader without moving what they are reading. */
  async function older() {
    if (view.loadingOlder || !thread.hasMore || folded) return;
    let mark = null;
    const added = await coach.loadOlder(() => { mark = { height: scroller.scrollHeight, top: scroller.scrollTop }; });
    if (!added || !mark || !scroller) return;
    await tick();
    scroller.scrollTop = mark.top + (scroller.scrollHeight - mark.height);
    lastTop = scroller.scrollTop;
    fillScreen();
  }
  // A first page shorter than the screen leaves nothing to scroll up by: the page before loads straight away.
  function fillScreen() {
    if (scroller && !folded && thread.hasMore && scroller.scrollHeight <= scroller.clientHeight + OLDER_PX) void older();
  }

  // The athlete is back (the screen opened, the tab or the window came to the front): an hour or more on,
  // the screen starts a new conversation, and an earlier one they opened folds again.
  function returned() {
    const at = Date.now();
    const lastWritten = Date.parse(thread.messages.at(-1)?.created_at ?? "") || 0;
    if (view.unfolded && at - Math.max(view.unfolded.at, lastWritten) > NEW_CONVERSATION_MS) view.unfolded = null;
    opened = at;
  }

  /** Open the earlier conversation above the one in view: at the end it lands above and the end stays;
   *  scrolled up, the reader's place is kept and the view rises to show the earlier messages' end. */
  async function unfold() {
    const mark = { height: scroller.scrollHeight, top: scroller.scrollTop };
    const stay = follow;
    view.unfolded = { through: thread.messages[start - 1].id, at: Date.now() };
    await tick();
    if (stay) { toEnd(); fillScreen(); return; }
    const grown = scroller.scrollHeight - mark.height;
    scroller.scrollTop = mark.top + grown;
    scroller.scrollBy({ top: -Math.min(grown, scroller.clientHeight / 2), behavior: reduced() ? "instant" : "smooth" });
    lastTop = scroller.scrollTop;
    fillScreen();
  }

  async function send() {
    const sent = coach.send();
    await tick();
    toEnd(true);
    await sent;
  }

  // ── A finished answer, read once to a screen reader ────────────────────────
  let said = $state("");
  const streamed = new Set();
  let announced = null;
  $effect(() => {
    const m = lastMessage;
    if (!m || m.role !== "coach") return;
    if (m.state === "streaming") { streamed.add(m.id); return; }
    if (m.state === "complete" && streamed.has(m.id) && announced !== m.id) {
      announced = m.id;
      if (thread.messages.some((look) => look.quiet && look.turn_id === m.turn_id)) return; // folded: nothing to read
      const box = document.createElement("div");
      box.innerHTML = renderMarkdown(messageText(m));
      said = box.textContent;
    }
  });
</script>

{#snippet looked(row)}
  <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.2" /><path d="M10.2 10.2 13.5 13.5" /></svg>
  <span>{row.name}</span><span class="when">{row.label}</span>
{/snippet}

<div class="scroller" bind:this={scroller} {onscroll}>
  <div class="column" bind:this={column}>
    {#if view.status === "error"}
      <div class="error"><LoadError what="the conversation" error={view.error} onretry={open} /></div>
    {:else if view.status !== "ready"}
      <Skeleton kind="chat" />
    {:else}
      {#if folded}
        <div class="earlier">
          <button type="button" aria-expanded="false" onclick={unfold}>
            <span>Earlier conversation</span>
            <span class="when">{dayLabel(lastFolded.created_at, now)}, {timeLabel(lastFolded.created_at)}</span>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 6.5 8 10l3.5-3.5" /></svg>
          </button>
        </div>
      {:else if thread.hasMore || view.olderFailed}
        <div class="older">
          {#if view.olderFailed}
            <button type="button" class="inline" onclick={older}>Show earlier messages</button>
          {:else}
            <span>Loading earlier messages</span>
          {/if}
        </div>
      {/if}
      {#if empty}
        <p class="empty">Ask about your training, your plan or a session.</p>
      {/if}
      <!-- The log's own changes are not read out (aria-live off): a finished answer is, below. -->
      <div class="log" role="log" aria-label="Conversation with the coach" aria-live="off"
           aria-busy={view.loadingOlder ? "true" : undefined}>
        {#each rows as row (row.message?.key ?? row.key)}
          {#if row.kind === "day"}
            <h2 class="day">{row.label}</h2>
          {:else if row.kind === "review" || row.kind === "check"}
            <!-- What traen sent in the night: named, not drawn as the athlete's words. -->
            <p class="review">
              <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2.5" y="3.5" width="11" height="10" rx="2" /><path d="M2.5 6.5h11 M5.5 2v3 M10.5 2v3" /></svg>
              <span>{row.kind === "review" ? "Weekly review" : "Review check"}</span><span class="when">{row.label}</span>
            </p>
          {:else if row.kind === "look"}
            <!-- What the coach looked at between two reviews; with nothing changed and nothing asked, its answer folds. -->
            {#if row.folds}
              <div class="look">
                <button type="button" aria-expanded={row.open} onclick={() => (looksOpen[row.key] = !row.open)}>
                  {@render looked(row)}
                  <svg class="chev" class:open={row.open} viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 6.5 8 10l3.5-3.5" /></svg>
                </button>
              </div>
            {:else}
              <p class="review">{@render looked(row)}</p>
            {/if}
          {:else if row.kind === "message"}
            <CoachMessage message={row.message} note={thread.note?.turnId === row.message.turn_id ? thread.note : null}
                          onretry={retryFor(row.message)}
                          retrying={retrying(row.message)}
                          fresh={settled && (!!row.message.local || row.message.state === "streaming")} />
          {:else if row.kind === "waiting"}
            <div class="waiting"><Thinking note={thread.note?.turnId === thread.turn?.id ? thread.note : null} /></div>
          {:else if row.kind === "failed"}
            <p class="ended">
              <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" /><path d="M8 4.8v3.7 M8 11.2v.01" /></svg>
              <span>The coach could not answer.</span>
              {#if !busy}<button type="button" class="inline" onclick={() => coach.retry(row.turnId)}>Retry</button>{/if}
            </p>
          {:else if row.kind === "stopped"}
            <p class="ended quiet">Stopped</p>
          {/if}
        {/each}
      </div>
    {/if}

    <div class="dock">
      {#if view.status === "ready"}
        <button type="button" class="to-end" class:shown={!atEnd} aria-label="Scroll to the latest message"
                tabindex={atEnd ? -1 : 0} aria-hidden={atEnd ? "true" : undefined} onclick={() => toEnd(true)}>
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4.5v11 M5.5 11l4.5 4.5 4.5-4.5" /></svg>
        </button>
      {/if}
      {#if view.reconnecting}<p class="status" role="status">Reconnecting</p>{/if}
      {#if view.notice}
        <p class="notice" class:cap={view.notice.kind === "cap"} role="alert">{view.notice.text}</p>
      {/if}
      <Composer bind:value={() => view.draft, (text) => coach.setDraft(text)} {busy} stopping={view.stopping}
                onsend={send} onstop={() => coach.stop()} />
    </div>
  </div>
  <p class="sr" aria-live="polite">{said}</p>
</div>

<style>
  /* The scroller: the whole content box, its gutters on both edges like the top bar's (AppShell). */
  .scroller { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow-y: auto; overflow-x: hidden;
           overscroll-behavior: contain; overflow-anchor: none; scrollbar-gutter: stable both-edges;
           -webkit-overflow-scrolling: touch; }
  /* The reading column: 760 px at most, the top bar's padding at its sides. */
  .column { flex: 1 0 auto; display: flex; flex-direction: column; width: 100%; max-width: calc(760px + 52px);
            margin: 0 auto; padding: 0 26px; }
  .log { display: flex; flex-direction: column; padding-bottom: var(--space-5); }
  .error { padding-top: var(--space-5); }
  /* A day's first message under its day, quiet and centred. */
  .day { margin: var(--space-6) 0 0; text-align: center; font: 600 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  /* The weekly review traen sent, and the check of it: a quiet row like the day's names, its time beside it. */
  .review { display: flex; justify-content: center; align-items: center; gap: var(--space-2); margin: var(--space-6) 0 0;
            font: 600 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .day + .review { margin-top: var(--space-2); }
  .review .when { font-weight: 500; color: var(--ink-3); }
  .review svg { flex: 0 0 auto; width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.6;
                stroke-linecap: round; stroke-linejoin: round; }
  /* A look with nothing to tell: the same row as a button that opens the coach's answer. */
  .look { display: flex; justify-content: center; margin-top: var(--space-4); }
  .day + .look { margin-top: 0; }
  .look button { text-align: left; } /* a name that wraps on a phone reads like the row that does not fold */
  .look .chev { transition: transform var(--dur-2) var(--ease-out); }
  .look .chev.open { transform: rotate(180deg); }
  /* The earlier conversation, folded: one quiet row at the top, like the day's names. */
  .earlier { display: flex; justify-content: center; margin-top: var(--space-3); }
  .earlier button, .look button { display: inline-flex; align-items: center; gap: var(--space-2); min-height: 44px;
                    padding: 0 var(--space-3); border: none; border-radius: var(--r-control); background: none;
                    cursor: pointer; font: 600 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2);
                    transition: color var(--dur-1) var(--ease-out); }
  .earlier .when, .look .when { font-weight: 500; color: var(--ink-3); }
  .earlier svg, .look svg { flex: 0 0 auto; width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.6;
                            stroke-linecap: round; stroke-linejoin: round; }
  .earlier button:active, .look button:active { transform: scale(0.98); }
  .earlier button:focus-visible, .look button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (hover: hover) and (pointer: fine) { .earlier button:hover, .look button:hover { color: var(--ink-0); } }
  .older { display: flex; justify-content: center; min-height: 44px; align-items: center; margin-top: var(--space-3);
           font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-3); }
  .empty { flex: 1; display: grid; place-items: center; margin: 0; padding: var(--space-7) var(--space-4); text-align: center;
           font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-2); }
  .waiting { margin-top: var(--space-5); }
  .ended { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); margin: var(--space-4) 0 0;
           font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-1); }
  .ended.quiet { color: var(--ink-2); }
  .ended svg { width: 16px; height: 16px; flex: 0 0 auto; fill: none; stroke: var(--missed); stroke-width: 1.6;
               stroke-linecap: round; }
  .inline { position: relative; padding: 0; border: none; background: none; cursor: pointer;
            font: 600 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-0); text-decoration: underline;
            text-underline-offset: 0.2em; }
  .inline::before { content: ""; position: absolute; inset: -12px -10px; }
  .inline:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 2px; }
  /* The dock: pinned at the scroller's foot, on the page's colour, so the thread passes under it. */
  .dock { position: sticky; bottom: 0; z-index: 2; margin-top: auto; padding: var(--space-2) 0 var(--space-5);
          background: var(--app-bg); }
  .status { margin: 0 0 var(--space-2); text-align: center; font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .notice { margin: 0 0 var(--space-2); padding: var(--space-3) var(--space-4); border-radius: var(--r-inner);
            background: var(--surface-2); font: 400 var(--fs-small)/1.45 var(--font-ui); color: var(--ink-1); }
  /* Back to the latest message: a round button over the composer, there only while the end is out of view. */
  .to-end { position: absolute; left: 50%; bottom: calc(100% + var(--space-3)); display: grid; place-items: center;
            width: 44px; height: 44px; margin-left: -22px; padding: 0; border: 1px solid var(--border-2);
            border-radius: var(--r-control); background: var(--surface); color: var(--ink-1); box-shadow: var(--shadow-card);
            cursor: pointer; opacity: 0; transform: translateY(6px) scale(0.96); pointer-events: none;
            transition: opacity var(--dur-1) var(--ease-out), transform var(--dur-2) var(--ease-out); }
  .to-end.shown { opacity: 1; transform: none; pointer-events: auto; }
  .to-end.shown:active { transform: scale(0.97); }
  .to-end svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round;
                stroke-linejoin: round; }
  .to-end:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (hover: hover) and (pointer: fine) { .to-end:hover { color: var(--ink-0); border-color: var(--border-control); } }
  @media (max-width: 720px) {
    .column { padding: 0 calc(var(--space-4) + env(safe-area-inset-right)) 0 calc(var(--space-4) + env(safe-area-inset-left)); }
    .dock { padding-bottom: var(--space-2); }
  }
</style>
