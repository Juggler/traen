// The Coach screen's state: the thread (coach.js) in a rune, its reads and writes, and the live stream.
//
// - Reads: `load()` is GET /api/coach (the latest messages and the running turn), the first read and
//   the resync after any gap in the stream; `loadOlder()` pages back before the oldest seq.
// - Writes: `send()` posts the draft, `stop()` the running turn's stop, `retry()` a failed turn's
//   retry. A send draws the athlete's message at once; a refusal puts the words back in the draft and
//   says why (`notice`): this month's budget used up (429 COACH_CAP_REACHED) in the server's own
//   sentence, a text the server will not take (422), the connection; a turn already running (409
//   TURN_RUNNING) resyncs. Stop pressed while the send is still on its way stops the turn it starts.
// - The stream (GET /api/coach/stream, an EventSource): open while the screen is shown (`connect`),
//   closed when it is left or the tab is hidden (`disconnect`). The browser reconnects on its own
//   with the Last-Event-ID it saw; when it gives up (an HTTP error, a dead proxy) or nothing has come
//   for STALE_AFTER_MS (the server pings every 15 s), the store resyncs with `load()` and opens a new
//   one, backing off. A new EventSource cannot set the header, so it names the last seq it holds as
//   `?last_event_id=`. `reconnecting` turns true only once the stream has been lost for
//   RECONNECTING_AFTER_MS, so a blip says nothing.
// - The draft is kept in the tab's session storage, so a reload keeps what was being written.
//
// `createCoach` takes what it touches (storage, EventSource, the clock), so tests hand it fakes; the
// screen uses the one `coach` below, which outlives a visit, so coming back to the screen shows the
// thread at once and resyncs behind it.
import { failureLine, fetchJson } from "./api.js";
import { tabStorage } from "./schemaReload.js";
import {
  applyEvent, applyTurn, createThread, isActive, latestSeq, localMessage, mergeMessages, oldestSeq,
  refusalOf, removeMessage, upsertMessage,
} from "./coach.js";

export const DRAFT_KEY = "traen.coach.draft";
/** The longest message the server takes. */
export const MAX_TEXT = 25000; // the server's limit (traen/chat/runtime.py)
export const RECONNECTING_AFTER_MS = 3000;
export const STALE_AFTER_MS = 45000;
const BACKOFF_MS = [1000, 2000, 4000, 8000, 15000];
const STREAM_EVENTS = ["message", "turn", "delta", "tool", "note", "ping"];
const CLOSED = 2; // EventSource.CLOSED

function readDraft(storage) {
  try {
    return storage?.getItem(DRAFT_KEY) ?? "";
  } catch {
    return "";
  }
}

export function createCoach({
  storage = tabStorage(),
  eventSource = () => globalThis.EventSource,
  clock = () => new Date(),
  timers = { set: (run, ms) => setTimeout(run, ms), clear: (id) => clearTimeout(id) },
} = {}) {
  const thread = $state(createThread());
  const view = $state({
    status: "idle", // idle · loading · ready · error (the first read failed)
    error: null,
    loadingOlder: false,
    olderFailed: false,
    sending: false,
    stopping: false,
    notice: null, // {kind: "cap" | "refused" | "error", text}
    draft: readDraft(storage),
    stream: "closed", // closed · connecting · open · lost
    reconnecting: false,
    unfolded: null, // the earlier conversation the athlete opened: {through: its last message's id, at: ms}
  });

  let loading = null;
  let source = null;
  let wanted = false;
  let attempt = 0;
  let lastEventId = null;
  let staleTimer = null;
  let lostTimer = null;
  let backoffTimer = null;
  let stopWanted = false;

  const busy = () => view.sending || isActive(thread.turn);

  function setDraft(text) {
    view.draft = text;
    try {
      if (text) storage?.setItem(DRAFT_KEY, text);
      else storage?.removeItem(DRAFT_KEY);
    } catch {
      // A tab without storage keeps the draft until it is closed.
    }
  }

  /** Take a read of the thread's latest page into the thread held here. */
  function absorb(data) {
    const incoming = data?.messages ?? [];
    const ours = latestSeq(thread);
    const theirOldest = incoming.find((m) => m.seq != null)?.seq ?? null;
    // A gap between what is held and the new page (more came while away than a page holds) starts over.
    const gap = !!data?.has_more && ours !== null && theirOldest !== null && theirOldest > ours;
    if (!thread.messages.length || gap) {
      const locals = thread.messages.filter((m) => m.local);
      thread.messages.splice(0, thread.messages.length);
      mergeMessages(thread, incoming);
      for (const m of locals) upsertMessage(thread, m);
      thread.hasMore = !!data?.has_more;
    } else {
      const held = oldestSeq(thread);
      mergeMessages(thread, incoming);
      if (theirOldest === null || held === null || theirOldest <= held) thread.hasMore = !!data?.has_more;
    }
    if (data?.turn) applyTurn(thread, data.turn);
    else if (isActive(thread.turn)) thread.turn = null;
    // With no turn running, a message still streaming that the server does not list was never stored.
    if (!isActive(thread.turn)) {
      const listed = new Set(incoming.map((m) => m.id));
      for (const m of [...thread.messages]) {
        if (m.state === "streaming" && m.seq == null && !listed.has(m.id)) removeMessage(thread, m.id);
      }
    }
  }

  /** GET /api/coach: the first read, and the resync. True when it landed. */
  function load() {
    loading ??= (async () => {
      const first = view.status !== "ready";
      if (first) view.status = "loading";
      try {
        absorb(await fetchJson("/api/coach", { cache: "no-store" }));
        view.status = "ready";
        view.error = null;
        return true;
      } catch (e) {
        if (first) {
          view.status = "error";
          view.error = e;
        }
        return false;
      } finally {
        loading = null;
      }
    })();
    return loading;
  }

  /** The page before the oldest message held. `beforeMerge` runs just before it lands (the screen marks
   *  its scroll there, to keep the reader's place). True when messages were added. */
  async function loadOlder(beforeMerge) {
    const before = oldestSeq(thread);
    if (view.loadingOlder || !thread.hasMore || before === null) return false;
    view.loadingOlder = true;
    view.olderFailed = false;
    try {
      const data = await fetchJson(`/api/coach/messages?before=${encodeURIComponent(before)}&limit=40`, { cache: "no-store" });
      beforeMerge?.();
      mergeMessages(thread, data?.messages);
      thread.hasMore = !!data?.has_more;
      return (data?.messages?.length ?? 0) > 0;
    } catch {
      view.olderFailed = true;
      return false;
    } finally {
      view.loadingOlder = false;
    }
  }

  function noticeFor(error) {
    const { code, message } = refusalOf(error);
    if (error?.status === 429 || code === "COACH_CAP_REACHED") {
      return { kind: "cap", text: message ?? "This month’s coach budget is used up." };
    }
    if (error?.status === 422) return { kind: "refused", text: message ?? "The coach can’t take this message." };
    return { kind: "error", text: failureLine(error) };
  }

  /**
   * Send the draft. Answers what happened: "empty" (nothing written), "busy" (a turn is running),
   * "sent", or "failed" (the words are back in the draft and `notice` says why).
   */
  async function send() {
    const text = view.draft.trim();
    if (!text) return "empty";
    if (busy()) return "busy";
    if (text.length > MAX_TEXT) {
      view.notice = { kind: "refused", text: `A message holds ${MAX_TEXT.toLocaleString("en-GB")} characters at most.` };
      return "failed";
    }
    view.notice = null;
    const local = localMessage(text, clock());
    upsertMessage(thread, local);
    view.sending = true;
    setDraft("");
    try {
      const data = await fetchJson("/api/coach/messages", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
      });
      if (data?.message) {
        upsertMessage(thread, data.message);
        removeMessage(thread, local.id);
      }
      if (data?.turn) applyTurn(thread, data.turn);
      if (!data?.message || !data?.turn) void load();
      return "sent";
    } catch (e) {
      // The stream's echo already took the local copy's place: the server has it, whatever the answer.
      const echoed = !thread.messages.some((m) => m.id === local.id);
      removeMessage(thread, local.id);
      if (echoed) {
        void load();
        return "sent";
      }
      if (!view.draft) setDraft(text);
      if (e?.status === 409 && refusalOf(e).code === "TURN_RUNNING") {
        await load();
        return "busy";
      }
      view.notice = noticeFor(e);
      return "failed";
    } finally {
      view.sending = false;
      if (stopWanted) {
        stopWanted = false;
        view.stopping = false;
        if (isActive(thread.turn)) void stop();
      }
    }
  }

  /** Stop the running turn (or, pressed while the send is on its way, the turn it starts). */
  async function stop() {
    const turn = thread.turn;
    if (view.sending && !isActive(turn)) {
      stopWanted = true;
      view.stopping = true;
      return;
    }
    if (!isActive(turn) || view.stopping) return;
    view.stopping = true;
    try {
      const data = await fetchJson(`/api/coach/turns/${encodeURIComponent(turn.id)}/stop`, { method: "POST" });
      if (data?.id) applyTurn(thread, data);
    } catch {
      // It may have ended on its own meanwhile: the server says where it stands.
      await load();
    } finally {
      view.stopping = false;
    }
  }

  /** Run a failed turn again. */
  async function retry(turnId) {
    if (!turnId || busy()) return;
    view.notice = null;
    try {
      const data = await fetchJson(`/api/coach/turns/${encodeURIComponent(turnId)}/retry`, { method: "POST" });
      if (data?.id) applyTurn(thread, data, { retried: true });
      else void load();
    } catch (e) {
      view.notice = noticeFor(e);
    }
  }

  // ── The stream ────────────────────────────────────────────────────────────
  function clear(timer) {
    if (timer !== null) timers.clear(timer);
    return null;
  }

  function markLive() {
    view.stream = "open";
    lostTimer = clear(lostTimer);
    view.reconnecting = false;
  }

  function markLost() {
    if (view.stream === "lost") return;
    view.stream = "lost";
    lostTimer = clear(lostTimer);
    lostTimer = timers.set(() => {
      lostTimer = null;
      if (view.stream === "lost" && wanted) view.reconnecting = true;
    }, RECONNECTING_AFTER_MS);
  }

  function closeSource() {
    staleTimer = clear(staleTimer);
    if (source) source.close();
    source = null;
  }

  function scheduleReconnect() {
    if (!wanted || backoffTimer !== null) return;
    const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
    attempt += 1;
    backoffTimer = timers.set(async () => {
      backoffTimer = null;
      if (!wanted) return;
      await load();
      if (wanted && !source) open();
    }, delay);
  }

  // Nothing at all (not even the server's ping) for this long: the connection is dead without saying so.
  function watch() {
    staleTimer = clear(staleTimer);
    staleTimer = timers.set(() => {
      staleTimer = null;
      if (!source) return;
      closeSource();
      markLost();
      scheduleReconnect();
    }, STALE_AFTER_MS);
  }

  function open() {
    const EventSourceClass = eventSource();
    if (!EventSourceClass) return;
    const after = lastEventId ?? latestSeq(thread);
    const url = `/api/coach/stream${after !== null ? `?last_event_id=${encodeURIComponent(after)}` : ""}`;
    if (view.stream === "closed") view.stream = "connecting";
    const es = new EventSourceClass(url);
    source = es;
    es.onopen = () => {
      if (source !== es) return;
      attempt = 0;
      markLive();
      watch();
    };
    es.onerror = () => {
      if (source !== es) return;
      markLost();
      // CONNECTING: the browser retries by itself, sending the Last-Event-ID it saw. CLOSED: it gave up.
      if (es.readyState === CLOSED) {
        closeSource();
        scheduleReconnect();
      }
    };
    for (const name of STREAM_EVENTS) {
      es.addEventListener(name, (event) => {
        if (source !== es) return;
        markLive();
        watch();
        if (/^\d+$/.test(event.lastEventId ?? "")) lastEventId = Math.max(lastEventId ?? 0, Number(event.lastEventId));
        let data;
        try {
          data = JSON.parse(event.data);
        } catch {
          return;
        }
        applyEvent(thread, name, data, clock());
      });
    }
    watch();
  }

  /** Open the stream, unless it is open or a reconnect is already on its way. */
  function connect() {
    wanted = true;
    if (source || backoffTimer !== null) return;
    open();
  }

  /** The network is back: try now rather than at the end of the backoff. */
  function reconnectNow() {
    if (!wanted || view.stream === "open") return;
    backoffTimer = clear(backoffTimer);
    closeSource();
    attempt = 0;
    void load().then(() => { if (wanted && !source) open(); });
  }

  function disconnect() {
    wanted = false;
    closeSource();
    backoffTimer = clear(backoffTimer);
    lostTimer = clear(lostTimer);
    view.stream = "closed";
    view.reconnecting = false;
  }

  /** Another account in this tab: nothing of the last one stays. */
  function reset() {
    disconnect();
    Object.assign(thread, createThread());
    Object.assign(view, { status: "idle", error: null, loadingOlder: false, olderFailed: false, sending: false,
                          stopping: false, notice: null, unfolded: null });
    lastEventId = null;
    attempt = 0;
    setDraft("");
  }

  return {
    thread, view, busy, setDraft, load, loadOlder, send, stop, retry, connect, disconnect, reconnectNow, reset,
    dismissNotice: () => { view.notice = null; },
  };
}

/** The screen's one store. */
export const coach = createCoach();
