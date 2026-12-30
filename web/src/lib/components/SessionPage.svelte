<script>
  import { completionsFor } from "../interactions.svelte.js";
  import { showsRecording } from "../recordingView.js";
  import { effectiveStatus } from "../status.js";
  import { loadSession } from "../pages.js";
  import { contentRendered } from "../navigationTiming.js";
  import { pagePayload } from "../pageRead.svelte.js";
  import LoadError from "./LoadError.svelte";
  import { closeLog } from "../sessionNav.svelte.js";
  import SessionDetail from "./SessionDetail.svelte";
  import Skeleton from "./Skeleton.svelte";

  // `day`: the athlete's day this page states, for App's midnight retry. `recorded`: the session's
  // recording is on the screen, which takes a wider column (desk.js). `oncloselog`: leave the one-set view.
  let { id, embedded = false, oncloselog = closeLog, refreshVersion = 0, onread = () => {}, day = $bindable(null), recorded = $bindable(false) } = $props();
  const page = pagePayload({
    key: () => id, load: loadSession, refresh: () => refreshVersion, onread: (p) => onread(p),
    missing: (e) => e.status === 404, onData: (session) => { day = session.today ?? null; }, keepError: true,
  });

  // Judged on the athlete's day the page states (`today`), never the browser's clock. `marked`: a
  // mark of the athlete's this page does not hold yet.
  const overlay = $derived(completionsFor(page.stamp));
  const session = $derived(page.data ? { ...page.data, status: effectiveStatus(page.data, overlay, page.data.today),
                                         marked: overlay[page.data.id] === true } : null);
  $effect(() => { recorded = showsRecording(session); });
  $effect(() => { if (page.loaded && !embedded) contentRendered("session", !page.loading && !page.error); });
</script>

{#if page.error}
  <LoadError what="this session" error={page.error} onretry={page.retry} retrying={page.loading} />
{/if}
{#if page.loaded}
  <SessionDetail {session} {embedded} {oncloselog} {refreshVersion} />
{:else if !page.error}
  <Skeleton kind="session" />
{/if}
