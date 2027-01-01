<script>
  import { tick, untrack } from "svelte";
  import AppShell from "./lib/components/AppShell.svelte";
  import Today from "./lib/components/Today.svelte";
  import CalendarPage from "./lib/components/CalendarPage.svelte";
  import Skeleton from "./lib/components/Skeleton.svelte";
  import LoadError from "./lib/components/LoadError.svelte";
  import Inbox from "./lib/components/Inbox.svelte";
  import Login from "./lib/components/Login.svelte";
  import SessionPage from "./lib/components/SessionPage.svelte";
  import { sessionNav, closeLog, closeSession, openSession } from "./lib/sessionNav.svelte.js";
  import { activityNav, closeActivity } from "./lib/activityNav.svelte.js";
  import { showWeek, weekNav } from "./lib/weekNav.svelte.js";
  import { PAGES, parseAppHash, routeHash } from "./lib/routes.js";
  import { DEFAULT_VIEW, VIEWS } from "./lib/views.js";
  import { drawable } from "./lib/stats/card.js";
  import { loadSnapshot, loadInOrder } from "./lib/pages.js";
  import { reloadForNewerSchema, tabStorage } from "./lib/schemaReload.js";
  import { preloadRecovered, reloadWhenOnline, withoutRecovery } from "./lib/preloadRecovery.js";
  import { readResource } from "./lib/readResource.js";
  import { contentRendered, navigationStarted } from "./lib/navigationTiming.js";
  import { bootstrapApp, readTodayState } from "./lib/bootstrap.js";
  import { auth } from "./lib/auth.svelte.js";
  import {
    completionsFor, invalidateSessionReports, loadInteractions, interactions, pageReadStamp,
  } from "./lib/interactions.svelte.js";
  import { invalidateActivityIndex } from "./lib/activity.svelte.js";
  import { setRefreshHandler, refreshNow, wireAutoRefresh } from "./lib/refresh.svelte.js";
  import { wireBuildCheck } from "./lib/build.js";
  import { postSeen, wireSeenBeacon } from "./lib/seen.js";
  import { syncPushSubscription } from "./lib/notifications.js";
  import { sync } from "./lib/sync.svelte.js";
  import { localToday, updatedStamp } from "./lib/dates.js";
  import { mergePlanCompletions } from "./lib/status.js";
  import { planTab, setPlanTab } from "./lib/planTab.svelte.js";
  import { createScrollMemory } from "./lib/scrollMemory.js";
  import { MediaQuery } from "svelte/reactivity";
  import { TODAY_QUERIES } from "./lib/desk.js";
  import { CHARTS_FROM } from "./lib/todayView.js";

  // The screens nothing of Today needs load the first time they open, so the opening chunk is Today's:
  // Stats (the reel and its cards, the index; m003 TASK-013, ARCH-017), the Coach, the Plan, the Profile
  // and an activity (the list and one activity's page). A loaded screen is kept, so the next visit opens it
  // at once: `{#await}` renders `{:then}` straight away for a value that is not a promise. `load()`
  // shares one download between the screen and App's reads; a module that did not come (Vite's helper
  // answers undefined while the recovery reload is on its way, preloadRecovery.js) is not kept, nor is
  // a failure. `ready` says the screen's code is in.
  function lazy(load) {
    let module = null;
    let pending = null;
    let ready = $state(false);
    return {
      get ready() { return ready; },
      load: () => module ?? (pending ??= load().then(
        (m) => { pending = null; if (m) { module = m; ready = true; } return m; },
        (e) => { pending = null; throw e; },
      )),
    };
  }
  const SCREENS = {
    stats: lazy(() => import("./lib/components/Stats.svelte")),
    coach: lazy(() => import("./lib/components/coach/Coach.svelte")),
    plan: lazy(() => import("./lib/components/PlanPage.svelte")),
    profile: lazy(() => import("./lib/components/profileScreens.js")),
    activity: lazy(() => import("./lib/components/activity/ActivityDetail.svelte")),
    activities: lazy(() => import("./lib/components/activity/ActivityIndex.svelte")),
    strength: lazy(() => import("./lib/components/strength/Strength.svelte")),
  };
  // The code each screen (App's `screen`) waits on; the Profile's parts are one chunk.
  const codeOf = (name) => SCREENS[["memory", "settings", "suggest"].includes(name) ? "profile" : name] ?? null;
  // The screens whose own read their lazily loaded code starts (pageRead.svelte.js, `onread`).
  const READ_IN_CODE = ["plan", "memory", "activity", "activities", "strength"];

  let mode = $state("today");
  // `todayRead` (`/api/today`): the opening summary and readiness. Calendar and session
  // details read independently; a summary is never used as a full session.
  // `snap` (`/api/snapshot`): the Stats and Profile read. Each has its own error.
  let todayRead = $state(null);
  let todayStamp = $state(0);  // the read that brought `todayRead` (completionsFor)
  let todayError = $state(null);
  let todayFresh = $state(false);
  let snap = $state(null);
  let error = $state(null);
  let snapshotFresh = $state(false);
  let refreshVersion = $state(0);
  let selected = $state(DEFAULT_VIEW);
  let activityMode = $state(null);  // "index" when on #/activities
  let strengthAt = $state(null);  // on #/strength: an exercise's key, "" for the list of them
  let behind = $state(null);  // the route behind this screen's history entry, where its Back goes; null when none was shown
  let profileSub = $state("overview"); // overview · memory · zones · settings · suggest
  let memoryAt = $state(null);  // Memory's page: a group's or an entry's id, null for its overview

  // ── Hash routing ──────────────────────────────────────────────────────────
  // #/today · #/coach · #/calendar[/<monday>] · #/plan · #/stats[/<viewId>] · #/session/<id>[/log] · #/strength[/<key>] ·
  // #/profile[/memory[/<id>]|/zones|/settings|/suggest]. The hash is the source of truth on load and on back/forward; state changes
  // write it back. Every #/coach… link opens the Coach page, an old one with a thread in it too.
  // Refresh keeps your place, links are shareable, and the phone back button
  // walks history instead of exiting the app.
  //
  // The route table is routes.js (pure, unit-tested); this only applies the
  // result to state. An overlay route (activity/session) deliberately leaves
  // `mode` alone — closing it returns you to the page underneath.
  function applyHash() {
    profileSub = "overview"; // cleared on every route, with Memory's page; the profile branch below re-sets them
    memoryAt = null;
    const r = parseAppHash(window.location.hash);
    activityNav.openKey = r.kind === "activity" ? r.key : null;
    activityMode = r.kind === "activities" ? "index" : null;
    sessionNav.openId = r.kind === "session" ? r.id : null;
    sessionNav.log = !!r.log;
    strengthAt = r.kind === "strength" ? r.key ?? "" : null;
    if (["activity", "activities", "session", "strength"].includes(r.kind)) return;
    // Past the overlays, this is a real page route.
    if (r.kind === "stats") {
      mode = "stats";
      // A card that no longer exists (an old link or bookmark) leaves the card already chosen, and
      // the hash follows it.
      if (r.viewId && VIEWS.some((v) => v.id === r.viewId)) selected = r.viewId;
      return;
    }
    if (r.kind === "profile") { mode = "profile"; profileSub = r.sub; memoryAt = r.at ?? null; return; }
    // The Week screen's week rides the hash (#/calendar/<monday>); a bare #/calendar is this week.
    if (r.kind === "calendar") { mode = "calendar"; showWeek(r.week); return; }
    if (r.mode === "calendar") showWeek(null);
    mode = r.mode;
  }
  applyHash();

  // Where a screen opens (scrollMemory.js): a new screen at its top, a screen gone Back to where it was
  // left; opening one session from another (the week's desktop panel) is a new screen too. A screen is
  // its route without the week a Calendar shows or the card Stats shows, which step in place. The page
  // scrolls the document on a phone and the shell's main column on a wide screen; both are kept.
  const mainColumn = () => document.querySelector("main.content");
  const scrollMemory = createScrollMemory({
    history: window.history,
    read: () => ({ y: window.scrollY, main: mainColumn()?.scrollTop ?? 0 }),
    write: ({ y, main }) => { window.scrollTo(0, y); mainColumn()?.scrollTo(0, main); },
  });
  const place = $derived([mode, activityNav.openKey ? "activity" : activityMode ?? "", activityNav.openKey ?? "",
    sessionNav.openId ?? "", sessionNav.log, strengthAt ?? "-", profileSub, memoryAt ?? ""].join("|"));
  $effect.pre(() => {
    void place;
    untrack(() => scrollMemory.leave());
  });
  // Every move between entries fires popstate, a link to the address already open too (which fires no
  // hashchange): that entry is the screen on show.
  $effect(() => {
    const kept = () => scrollMemory.keep();
    window.addEventListener("popstate", kept);
    return () => window.removeEventListener("popstate", kept);
  });

  $effect(() => {
    const on = () => applyHash();
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  });
  $effect(() => {
    const want = routeHash(activityNav.openKey ? { kind: "activity", key: activityNav.openKey }
      : sessionNav.openId ? { kind: "session", id: sessionNav.openId, log: sessionNav.log }
      : activityMode === "index" ? { kind: "activities" }
      : strengthAt != null ? { kind: "strength", key: strengthAt }
      : mode === "profile" ? { kind: "profile", sub: profileSub, at: memoryAt }
      : mode === "stats" ? { kind: "stats", viewId: selected }
      : mode === "calendar" ? { kind: "calendar", week: weekNav.start }
      : { kind: "mode", mode });
    const cur = window.location.hash;
    if (cur === want) return;
    // Chart-to-chart flips (including swipes) and week-to-week steps replace the entry — back
    // should leave Stats or the Week, not replay every chart or week. Everything else is a real
    // navigation.
    // A flip keeps the entry's state, which carries its scroll mark (scrollMemory.js).
    const flip = (prefix) => cur.startsWith(prefix) && want.startsWith(prefix);
    if (flip(routeHash({ kind: "stats" })) || flip(routeHash({ kind: "calendar" }))) {
      history.replaceState(history.state, "", want);
      scrollMemory.stepped();
    } else if (cur === `${want}/log`) {
      // The one-set view put away, opened past its session's screen (`leaveLog`): the screen takes its place in history.
      history.replaceState(history.state, "", want);
      scrollMemory.stepped();
    } else window.location.hash = want;
  });
  /** An activity that completed a planned session is that session's screen: its address, an old link's or a
   *  shoe's, becomes the session's in the same history entry, so Back never lands on it again. */
  function showPlanned(id) {
    history.replaceState(history.state, "", routeHash({ kind: "session", id }));
    activityNav.openKey = null;
    openSession(id);
  }
  // After the hash effect above, so a navigation the app made has its own history entry by now.
  $effect(() => {
    void place;
    untrack(() => {
      scrollMemory.arrive();
      const from = scrollMemory.cameFrom();
      behind = from ? parseAppHash(new URL(from).hash) : null;
    });
  });
  // An in-app Back is the browser's Back when the screen was opened from one this tab showed, so the
  // screen returned to opens where it was left; opened from a link or a notification, it closes.
  const backOr = (close) => () => (scrollMemory.cameFrom() ? history.back() : close());

  // The one-set view goes back to its session's screen; opened past it (Today, a link), the screen takes the view's
  // place in history, so its own Back never opens the log again.
  const leaveLog = () => (scrollMemory.cameFrom()?.endsWith(routeHash({ kind: "session", id: sessionNav.openId })) ? history.back() : closeLog());

  // A page of Memory goes back to its overview: where the athlete left it, when they came from there.
  const MEMORY = routeHash({ kind: "profile", sub: "memory" });
  const backToMemory = () => (scrollMemory.cameFrom()?.endsWith(MEMORY) ? history.back() : (memoryAt = null));
  // So does an exercise, to the list of them. Opened past it (a Stats card, a link), the list takes the exercise's
  // place in history, at its top, so the list's own Back leads on and not into the exercise again.
  function backToStrength() {
    if (behind?.kind === "strength" && !behind.key) return history.back();
    history.replaceState(history.state, "", routeHash({ kind: "strength" }));
    window.scrollTo(0, 0);
    mainColumn()?.scrollTo(0, 0);
    strengthAt = "";
  }

  // Overlay routes have their own data even when mode names the page underneath.
  // Profile sub-pages with independent reads never need a snapshot.
  const screen = $derived(activityNav.openKey ? "activity"
    : sessionNav.openId ? "session" : activityMode ? "activities" : strengthAt != null ? "strength"
    : mode === "profile" && !["overview", "zones"].includes(profileSub) ? profileSub : mode);
  // Keep an individual detail navigation distinct from another on the same screen.
  // These identifiers stay internal; measurements receive only the screen name.
  const visibleRoute = $derived({ screen, session: sessionNav.openId, activity: activityNav.openKey,
    week: weekNav.start, exercise: strengthAt, profile: profileSub, memory: memoryAt });
  let foregroundRead = Promise.resolve(true);
  const trackForeground = (pending) => { foregroundRead = pending; };
  const todayResource = readResource((current) => {
    if (auth.checked && !auth.email) return false;
    const issued = pageReadStamp();
    return readTodayState({
      onData: (data) => {
        if (current()) {
          todayRead = data; todayStamp = issued; todayError = null; todayFresh = true;
          setPlanTab(data.has_plan, auth.email);
        }
      },
      onError: (e) => { if (current() && !todayRead) todayError = e; },
    });
  }, () => screen === "today" || !auth.checked);
  // A Today wide enough for Stats' cards (its `CHARTS_FROM` columns, todayView.js) reads Stats' snapshot too,
  // after its own read and again on each refresh, so its cards and Stats share one read.
  const todayCharts = new MediaQuery(TODAY_QUERIES[CHARTS_FROM - 2]);
  const snapshotResource = readResource(async (current) => {
    if (!auth.email) return false;
    const version = auth.version;
    const written = interactions.planVersion;
    try {
      const data = await loadSnapshot();
      if (version !== auth.version || !current()) return false;
      // Older than a write answered meanwhile, whose card shows what it was answered (editInPlace.svelte.js): not
      // taken over a page on screen. The refresh that write asked for waits its turn and reads the page again.
      if (snap && written !== interactions.planVersion) return false;
      // A server ahead of this bundle (a deploy since the tab opened): the new bundle draws it.
      if (reloadForNewerSchema(data, tabStorage(), () => window.location.reload())) return false;
      snap = data;
      error = null;
      snapshotFresh = true;
      return true;
    } catch (e) {
      if (version === auth.version && current() && !snap) error = e;
      return false;
    }
  }, () => ["stats", "profile"].includes(screen) || (screen === "today" && todayCharts.current));
  const stateResource = readResource((current) => auth.email ? loadInteractions(current) : false,
    () => ["today", "session", "calendar", "plan"].includes(screen));
  const readToday = () => todayResource.ensure();
  const readSnapshot = () => snapshotResource.ensure();
  // A wide Today's read that failed leaves Today's charts out (`chartsFailed`), never Stats' own: it is read
  // again on the next refresh, and on the next visit to Stats or Profile, which shows its error only if that
  // read fails too.
  let chartsFailed = $state(false);
  $effect(() => {
    void refreshVersion;
    if (screen !== "today" || !todayCharts.current || !auth.email || !todayRead?.plan) return;
    untrack(async () => {
      const ok = await readSnapshot();
      chartsFailed = !ok && !snap;
      if (!ok && screen === "today") { snapshotResource.invalidate(); error = null; }
    });
  });
  async function readVisible(wanted = visibleRoute) {
    const version = auth.version;
    const current = () => version === auth.version && !!auth.email && wanted === visibleRoute;
    // Child effects register the visible read during this flush. Its primary
    // content lands before auxiliary interactions are fetched. A screen whose code loads when it
    // first opens registers its read once that code has landed and mounted, so that is waited for
    // first: a cold #/plan (the "Plan updated" push) reads /api/plan before /api/state, and the
    // read awaited below is the screen's own, not the previous screen's.
    let primaryOk = true;
    if (READ_IN_CODE.includes(wanted.screen)) {
      primaryOk = await Promise.resolve().then(codeOf(wanted.screen).load).then(Boolean, () => false);
    }
    await tick();
    if (primaryOk && ["session", "calendar", "plan", "memory", "activity", "activities", "strength"].includes(wanted.screen)) {
      try { primaryOk = (await foregroundRead) !== false; } catch { primaryOk = false; }
    }
    if (!current()) return true;
    const ok = await loadInOrder(wanted.screen, {
      readToday, readSnapshot, readState: () => stateResource.ensure(), current,
    });
    return primaryOk && ok;
  }
  function bootstrap() {
    auth.error = null;
    return bootstrapApp(screen, { readToday });
  }
  $effect.pre(() => {
    const wanted = screen;
    // Item identifiers trigger new samples but are never passed to telemetry.
    void sessionNav.openId; void activityNav.openKey; void weekNav.start; void profileSub; void strengthAt;
    untrack(() => navigationStarted(wanted));
  });
  let accountVersion = auth.version;
  $effect(() => {
    const version = auth.version;
    if (version === accountVersion) return;
    accountVersion = version;
    untrack(() => {
      todayRead = null; todayError = null; snap = null; error = null;
      todayFresh = false; snapshotFresh = false;
      planTab.shown = false;  // another account's flag is not this one's
      for (const resource of [todayResource, snapshotResource, stateResource]) resource.invalidate();
    });
  });
  // Identity is the only startup-specific read. Navigation and refresh share
  // the same resource barriers; no second startup queue can race them. The opening screen's code,
  // when it loads on first open, downloads beside the identity read rather than after it (a failure
  // is the screen's to show, as it renders).
  $effect(() => {
    untrack(() => {
      const code = codeOf(screen);
      if (code) Promise.resolve().then(code.load).catch(() => {});
      bootstrap();
    });
  });
  let firstRead = $state(false);  // the first screen's reads have landed
  $effect(() => {
    const wanted = visibleRoute;
    if (auth.email) untrack(() => readVisible(wanted).then(() => { firstRead = true; }));
  });
  // Once the first screen is up, the other screens' code downloads while the browser is idle, so a tab
  // left open across a deploy (which replaces the hashed chunks) already holds it. A failure here
  // reloads nothing (`withoutRecovery`). With every screen's code in, this build is whole: the recovery
  // reload's mark is cleared (preloadRecovery.js), so the next deploy gets its own reload.
  $effect(() => {
    if (!firstRead) return;
    const idle = window.requestIdleCallback ?? ((run) => setTimeout(run, 1000));
    const cancel = window.cancelIdleCallback ?? clearTimeout;
    const id = idle(() => {
      withoutRecovery(() => Promise.allSettled(Object.values(SCREENS).map((code) => Promise.resolve().then(code.load))))
        .then((all) => { if (all.every((r) => r.status === "fulfilled" && r.value)) preloadRecovered(tabStorage()); });
    }, { timeout: 5000 });
    return () => cancel(id);
  });
  // A lazy screen's "Try again" (`lazyScreen` below).
  let reloading = $state(false);
  const reloadApp = () => { if (!reloading) { reloading = true; reloadWhenOnline(); } };
  $effect(() => {
    if (screen === "profile" && snap && SCREENS.profile.ready) contentRendered("profile", snapshotFresh);
  });
  // A read that failed is retried from the screen's error card (m003 UX-017).
  let retrying = $state(false);
  async function retry(read) {
    if (retrying) return;
    retrying = true;
    try {
      await read();
    } finally {
      retrying = false;
    }
  }
  const retryToday = () => retry(() => { todayResource.invalidate(); return readToday(); });
  const retrySnapshot = () => retry(() => { snapshotResource.invalidate(); return readSnapshot(); });
  const retryBootstrap = () => retry(() => {
    // A failed Today bootstrap may also have failed its /me recovery. An explicit
    // retry must re-open the identity read, not reuse that settled failure.
    todayResource.invalidate();
    auth.checked = false;
    return bootstrap();
  });

  // Engagement beacon: tell the server the app was actually OPENED (stamps
  // users.last_seen_at, which the operator reads). A deliberate POST — the
  // background refetches above are GETs and intentionally don't count (seen.js
  // says why).
  $effect(() => { if (auth.email) postSeen(); });
  $effect(() => wireSeenBeacon(() => !!auth.email));
  // Push housekeeping: re-post this browser's live push subscription (if it has
  // one) so the server's device record follows endpoint/key rotations and
  // last_seen_at stays honest. Fire-and-forget; a no-op on devices without one.
  $effect(() => { if (auth.email) syncPushSubscription(); });

  // Writes/wakes invalidate offscreen data without computing it. The visible
  // resource refreshes first, sharing in-flight reads with startup and navigation.
  // Every trigger re-reads the plan and the state (/api/state: the check-ins), a sync too: the
  // activity a sync matches to a planned session changes which check-ins are asked
  // (traen/interactions/schedule.py), and a sync that re-read the plan alone left Today's
  // check-ins stale (an outside review).
  setRefreshHandler(async () => {
    if (!auth.email) return;
    todayFresh = false;
    snapshotFresh = false;
    todayResource.invalidate();
    snapshotResource.invalidate();
    // Beside the plan: Today's recent activities and the post-session records on screen.
    invalidateActivityIndex();
    invalidateSessionReports();
    // The single session/week reload signal, emitted before auxiliary work.
    // Components must not also subscribe to the original planVersion signal.
    refreshVersion += 1;
    stateResource.invalidate();
    if (!(await readVisible())) throw new Error("Refresh did not finish");
  });
  $effect(() => wireAutoRefresh());
  // A page left open across a deploy reloads into the new build when the athlete comes back (build.js).
  $effect(() => wireBuildCheck());
  // Both refetch effects call refreshNow inside untrack: an async action invoked
  // from an effect runs its synchronous prefix under that effect's tracking, so
  // every signal it touches on the way to its first await would silently become
  // a trigger for it. Only the named signal above each effect should re-run it.
  //
  // A completed header sync brought new data — refetch it, the freshness stamp and the
  // check-ins it changes so they land without a reload.
  $effect(() => {
    if (sync.completedAt) untrack(() => refreshNow());
  });
  // A completion toggle wrote (or deleted) a real manual activity row — the
  // plan status and every load/stats view changed with it, so refetch.
  $effect(() => {
    if (interactions.planVersion) untrack(() => refreshNow());
  });

  // The browser's midnight is only a trigger to refetch, so a dashboard left open across it rolls
  // over without a reload and the new day's check-ins appear. "Today" itself is the day each page
  // states: the server builds it for the athlete's day, in the athlete's zone. A browser in a
  // different zone from the athlete's refetches at the browser's midnight, not the athlete's.
  // A server clock behind the browser's still sends yesterday's page: while the page on screen (the
  // Session page's, else Today's) states a day before the browser's, it is asked again, backing off,
  // at most three times per rollover. A second's margin keeps a tick a little early from slipping.
  const MIDNIGHT_RETRIES = 3;
  let browserDay = localToday();
  let midnightTries = MIDNIGHT_RETRIES;  // none until a rollover
  let nextTryAt = 0;
  let sessionDay = $state(null);  // the day the Session page on screen states
  let sessionRecorded = $state(false);  // whether it shows a recording, which takes a wider column
  $effect(() => {
    const id = setInterval(() => {
      const t = localToday();
      const now = Date.now();
      if (t !== browserDay) {
        browserDay = t;
        midnightTries = 0;
        nextTryAt = now + 60_000 - 1_000;
        refreshNow();
        return;
      }
      const pageDay = screen === "session" ? sessionDay : todayRead?.plan?.today;
      if (midnightTries < MIDNIGHT_RETRIES && pageDay && pageDay < browserDay && now >= nextTryAt) {
        midnightTries += 1;
        nextTryAt = now + 60_000 * 2 ** midnightTries - 1_000;
        refreshNow();
      }
    }, 60_000);
    return () => clearInterval(id);
  });

  // The freshness stamp is the plan read's: it is what the first screens show.
  const meta = $derived(todayRead ? updatedStamp(todayRead.generated_at) : snap ? updatedStamp(snap.generated_at) : "");
  const mergedPlan = $derived(
    todayRead?.plan ? mergePlanCompletions(todayRead.plan, completionsFor(todayStamp), todayRead.plan.today) : null,
  );
  const titles = Object.fromEntries(PAGES.map((p) => [p.id, p.label]));
  // An opened screen's way back, named for the screen beneath it (TopBar): an activity or a session opened
  // from the list goes back to it, an activity opened over a session to the session, everything else to the
  // page under it. An exercise and its sessions open each other, and Back says which.
  // A phase, a goal or a rule opened from the Plan is read within it: its tab stays the Plan's, and Back returns to
  // the line it was opened from (the phone review of 12-27: it led to Memory's overview, under Profile).
  const inPlan = $derived(mode === "profile" && !!memoryAt && behind?.kind === "mode" && behind.mode === "plan");
  // A goal opened from the Profile's overview goes back to it, not to Memory's.
  const fromOverview = $derived(mode === "profile" && !!memoryAt && behind?.kind === "profile" && behind.sub === "overview");
  const beneath = $derived(behind?.kind === "strength" && behind.key ? "Exercise" : titles[mode] ?? "Today");
  const back = $derived(
    activityNav.openKey ? { label: activityMode === "index" ? "Activities" : sessionNav.openId ? "Session" : beneath,
                            onback: backOr(closeActivity) }
    : sessionNav.openId ? { label: activityMode === "index" ? "Activities" : beneath, onback: backOr(closeSession) }
    : activityMode === "index" ? { label: beneath, onback: backOr(() => (activityMode = null)) }
    : strengthAt && behind?.kind === "session" ? { label: "Session", onback: () => history.back() }
    : strengthAt ? { label: "Strength", onback: backToStrength }
    : strengthAt === "" ? { label: beneath, onback: backOr(() => (strengthAt = null)) }
    : mode === "profile" && profileSub === "suggest" ? { label: "Settings", onback: () => (profileSub = "settings") }
    : inPlan ? { label: "Plan", onback: () => history.back() }
    : fromOverview ? { label: "Profile", onback: () => history.back() }
    : mode === "profile" && memoryAt ? { label: "Memory", onback: backToMemory }
    : null
  );
  const title = $derived(
    activityNav.openKey ? "Activity"
    : sessionNav.openId ? "Session"
    : activityMode === "index" ? "Activities"
    : strengthAt != null ? (strengthAt ? "Exercise" : "Strength")
    : inPlan ? "Plan"
    : mode === "profile" && profileSub === "suggest" ? "Suggestion"
    : mode === "profile" && profileSub !== "overview" ? `Profile · ${profileSub[0].toUpperCase()}${profileSub.slice(1)}`
    : (titles[mode] ?? "Traen")
  );
</script>

{#if !auth.checked}
  <main class="boot-shell" aria-label="Loading Traen"><h1>Traen</h1><Skeleton kind="today" /></main>
{:else if auth.error && !auth.email}
  <main class="boot-shell"><LoadError what="your account" error={auth.error} onretry={retryBootstrap} {retrying} /></main>
{:else if !auth.email}
  <Login forbidden={auth.forbidden} />
{:else}
<AppShell active={inPlan ? "plan" : mode} onselect={(m) => { mode = m; closeSession(); closeActivity(); activityMode = null; strengthAt = null; profileSub = "overview"; memoryAt = null; showWeek(null); }}
          {title} {meta} {back} withPlan={planTab.shown || inPlan || mode === "plan"} screen={screen === "session" && sessionRecorded ? "recording" : screen}>
  {#snippet body()}
    {#if activityNav.openKey}
      {#snippet activity(m)}
        <m.default key={activityNav.openKey} {refreshVersion} onread={trackForeground} onplanned={showPlanned} />
      {/snippet}
      {@render lazyScreen(SCREENS.activity, activity)}
    {:else if sessionNav.openId}
      {#key sessionNav.openId}<SessionPage id={sessionNav.openId} {refreshVersion} onread={trackForeground} oncloselog={leaveLog}
                                                bind:day={sessionDay} bind:recorded={sessionRecorded} />{/key}
    {:else if activityMode === "index"}
      {#snippet activities(m)}<m.default {refreshVersion} onread={trackForeground} />{/snippet}
      {@render lazyScreen(SCREENS.activities, activities)}
    {:else if strengthAt != null}
      {#snippet strength(m)}<m.default at={strengthAt} {refreshVersion} onread={trackForeground} />{/snippet}
      {@render lazyScreen(SCREENS.strength, strength)}
    {:else if mode === "today"}
      {#if todayError}
        <!-- The check-ins load on their own: a failed read does not stop the athlete
             answering them (m003 UX-017). -->
        <div class="today-error">
          <LoadError error={todayError} onretry={retryToday} {retrying} />
          <Inbox />
        </div>
      {:else if !todayRead}
        <Skeleton kind="today" />
      {:else}
        <Today plan={mergedPlan} readiness={todayRead.readiness} fresh={todayFresh} {snap} snapFailed={chartsFailed}
               hasPlan={!!todayRead.has_plan} {refreshVersion} />
      {/if}
    {:else if mode === "coach"}
      <!-- The athlete's thread with the coach: its own reads and its live stream (coachStore.svelte.js). -->
      {#snippet coachScreen(m)}<m.default />{/snippet}
      {@render lazyScreen(SCREENS.coach, coachScreen, "chat")}
    {:else if mode === "calendar"}
      <CalendarPage {refreshVersion} onread={trackForeground} />
    {:else if mode === "plan"}
      <!-- The plan above the sessions; a week opens in the Calendar, the check-ins on Today. -->
      {#snippet plan(m)}
        <m.default {refreshVersion} onread={trackForeground} ontoday={() => (mode = "today")}
                   onweek={(monday) => { showWeek(monday); mode = "calendar"; }} />
      {/snippet}
      {@render lazyScreen(SCREENS.plan, plan)}
    {:else if mode === "profile"}
      {#snippet profile({ Memory, Profile, ProfileNav, Settings, Suggest, Zones })}
        <!-- Suggest, Memory and Settings load their own data, reachable even when the snapshot failed; the
             overview and the zones read the same profile payload, so they share one set of load guards. -->
        {#if profileSub === "suggest"}
          <Suggest />
        {:else}
          {#if !memoryAt}<ProfileNav active={profileSub} onselect={(section) => (profileSub = section)} />{/if}
          {#if profileSub === "memory"}
            <Memory at={memoryAt} {refreshVersion} onread={trackForeground} />
          {:else if profileSub === "settings"}
            <Settings onsuggest={() => (profileSub = "suggest")} />
          {:else if error}
            <LoadError error={error} onretry={retrySnapshot} {retrying} />
          {:else if !snap}
            <Skeleton />
          {:else if profileSub === "zones"}
            <Zones profile={snap.profile} />
          {:else}
            <Profile profile={snap.profile} shoes={snap.shoes ?? null} />
          {/if}
        {/if}
      {/snippet}
      {@render lazyScreen(SCREENS.profile, profile)}
    {:else if error}
      <LoadError error={error} onretry={retrySnapshot} {retrying} />
    {:else if !drawable(snap)}
      <!-- Not loaded yet; or a snapshot of the old shape, from a deploy in progress, which holds no
           card to draw until a refresh brings the new one. -->
      <Skeleton kind="chart" />
    {:else}
      <!-- A phone swipes (or arrows) between the cards, index in a sheet, immersive when held
           sideways; swiping writes the active view back into the #/stats/<id> hash. A wide screen
           lays them out in a grid. -->
      {#snippet stats(m)}
        <m.default {snap} fresh={snapshotFresh} initialViewId={selected} onviewchange={(id) => (selected = id)} />
      {/snippet}
      {@render lazyScreen(SCREENS.stats, stats, "chart")}
    {/if}
  {/snippet}
</AppShell>
{/if}

<!-- A screen whose code loads the first time it opens (`lazy`): the skeleton while it comes, the screen
     once it is in, and the error card when it could not load (a deploy replaced the chunk, or the
     network dropped), whose "Try again" reloads the page: a browser keeps a failed import, so only a
     reload asks for the code again. A module that did not come keeps the skeleton: the recovery
     reload is on its way (preloadRecovery.js). -->
{#snippet lazyScreen(code, show, skeleton)}
  {#await code.load()}
    <Skeleton kind={skeleton} />
  {:then m}
    {#if m}{@render show(m)}{:else}<Skeleton kind={skeleton} />{/if}
  {:catch failure}
    <LoadError what="this screen" error={failure} onretry={reloadApp} retrying={reloading} />
  {/await}
{/snippet}

<style>
  .boot-shell { min-height: 100dvh; padding: var(--space-5); background: var(--app-bg); }
  .boot-shell h1 { max-width: 640px; margin: 0 auto var(--space-5); font: 700 var(--fs-title) var(--font-display);
                  color: var(--ink-0); }
  /* Today with a failed snapshot: the error card, then the check-ins, in Today's column. */
  .today-error { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column;
                 gap: var(--space-4); min-width: 0; }
</style>
