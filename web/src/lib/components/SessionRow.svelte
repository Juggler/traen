<script>
  // One planned session on the Week screen (m003 UX-009): its sport as a glyph and a word, its
  // title, its state as a mark and a word (with how closely a done session followed the plan, in
  // words), "Key" beside the title when it applies, and on the right its planned time in the
  // figures' face over its main target ("245 W", "5:07–5:46 /km"). A done session whose time
  // differs from the plan shows the time it took over "planned 50 min", as Session states it. The
  // week's shape is drawn once, above the days, so a row carries no bar. The whole row opens the
  // session; its description is its day (`dayId`, the agenda's words for it). `selected` marks the
  // session open beside the week on a wide screen. The row is two lines whatever it holds, so a
  // week's height never depends on its titles or its progress (UX-009): a long title ends in an
  // ellipsis before its tag, and the line under it keeps its state word whole, the rest cut short;
  // a screen reader hears both in full.
  import SportGlyph from "./SportGlyph.svelte";
  import StateMark from "./StateMark.svelte";
  import { durationParts, fmtDuration } from "../durations.js";
  import { displayTitle, SPORT_LABEL } from "../words.js";
  import { doneMinutes, rowAmount, rowTarget, verdictWords } from "../weekView.js";
  import { sessionState } from "../status.js";

  let { session, selected = false, onopen, dayId = null } = $props();
  const status = $derived(sessionState(session));
  const verdict = $derived(verdictWords(session));
  // The time it took, when that is not what was planned (a minute either way is the plan's).
  const took = $derived.by(() => {
    const done = doneMinutes(session);
    return done != null && Math.abs(done - (session.duration_min ?? 0)) >= 1 ? done : null;
  });
  const time = $derived(durationParts(took ?? session.duration_min));
  const amount = $derived(time ? null : rowAmount(session));
  const target = $derived(took != null
    ? (session.duration_min ? `planned ${fmtDuration(session.duration_min)}` : "not timed in the plan")
    : rowTarget(session));
  const sport = $derived(SPORT_LABEL[session.sport] ?? SPORT_LABEL.other);
</script>

<!-- The selected band covers the whole item. -->
<div class="item" class:selected>
<button class="row" class:selected class:missed={session.status === "missed"} aria-current={selected ? "true" : undefined}
        aria-describedby={dayId ?? undefined} data-session={session.id}
        onclick={() => onopen?.(session.id)}>
  <SportGlyph sport={session.sport} size={24} bare />
  <span class="main">
    <span class="ttl"><span class="tt">{displayTitle(session.title)}</span>{#if session.key}<span class="sr">, key session</span><span class="tag" aria-hidden="true">Key</span>{/if}</span>
    <span class="meta">
      <span class="st {status.mark}"><StateMark mark={status.mark} />{status.label}</span>
      {#if verdict}<span class="vd">{verdict}</span>{/if}
      <span class="sport">{sport}</span>
    </span>
  </span>
  {#if time || amount || target}
    <span class="amtcol">
      {#if time}<span class="amt tnum"><span class="av">{time.value}</span><span class="au">{time.unit}</span></span>
      {:else if amount}<span class="amt tnum"><span class="au">{amount}</span></span>{/if}
      {#if target}<span class="tgt tnum">{target}</span>{/if}
    </span>
  {/if}
</button>
</div>

<style>
  .row { display: flex; align-items: center; gap: var(--space-2); width: 100%; min-width: 0; min-height: 44px;
         padding: 2px var(--space-2); border: none; border-radius: var(--r-input); background: none;
         text-align: left; cursor: pointer; }
  .row:hover .tt { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .row > :global(svg) { flex: 0 0 auto; }
  /* The session open beside the week: the selected state, the one place the accent marks a row.
     On its panel colour the two words whose colour misses 4.5:1 there take ink; the mark keeps
     the colour (as on today's band). */
  .item.selected { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--accent); border-radius: var(--r-input); }
  .row.selected .st.partial, .row.selected .st.modified { color: var(--ink-1); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .ttl { display: flex; align-items: baseline; min-width: 0; font: 600 var(--fs-ui)/1.3 var(--font-ui);
         color: var(--ink-0); }
  .tt, .vd, .sport { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .missed .ttl { color: var(--ink-2); }
  .meta { display: flex; align-items: center; gap: 0 var(--space-2); min-width: 0; overflow: hidden;
          white-space: nowrap; font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); }
  .st { flex: 0 0 auto; display: inline-flex; align-items: center; gap: var(--space-1); font-weight: 600;
        color: var(--ink-1); }
  .st.done { color: var(--done-ink); }
  .st.partial, .st.modified { color: var(--partial); }
  .st.missed { color: var(--missed); }
  .sport::before, .vd::before { content: "·"; margin-right: var(--space-2); color: var(--ink-3); }
  .ttl .tag { flex: 0 0 auto; margin-left: var(--space-2); white-space: nowrap; }
  .tag { padding: 0 var(--space-2); border: 1px solid var(--border-control); border-radius: var(--r-chip);
         font: 600 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-1); }
  /* The training carries the row's weight: the time in the figures' face, the target under it. */
  .amtcol { flex: 0 0 auto; max-width: 45%; display: flex; flex-direction: column; align-items: flex-end; }
  .amt { display: inline-flex; align-items: baseline; gap: var(--space-1); white-space: nowrap; }
  .av { font: var(--fw-figure) var(--fs-num)/1 var(--font-display); font-stretch: var(--display-stretch);
        font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .au { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .tgt { font: 600 var(--fs-meta)/1.3 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-1);
         white-space: nowrap; }
  .missed .av, .missed .tgt { color: var(--ink-2); }
</style>
