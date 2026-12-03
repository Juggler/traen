<script>
  // One planned session on the Week screen (m003 UX-009), read as every list row is (DESIGN.md, Rows): its
  // sport as a glyph (a screen reader hears it as a word), its title on the row's width, a line under it,
  // and the chevron that says it opens. The line leads with the figures in one order, so the time stands
  // at the same place on every row and the eye runs down it: the time ("45 min", "1:00 h"), the distance
  // (estimated, or covered once done), "Key" when it applies (the word Today's card says, the week's
  // bars a dot), then what fits of the time planned when the time it took differs ("planned 50 min", as
  // Session states it), the main target and how closely it followed the plan: the time and the distance
  // lead, so a narrow line drops the rest first. The state, a
  // mark and a word, stands at the line's end before the chevron, so it never pushes a figure aside (the
  // design critic of 2026-12-03); a planned session's says nothing (the date does, DESIGN.md principle
  // 3), nor does today's (its band does). The week's shape is drawn once, above the days, so a row
  // carries no bar. The whole row opens the session; its description is its day (`dayId`, the agenda's
  // words for it). `selected` marks the session open beside the week on a wide screen. The row is two
  // lines whatever it holds, so a week's height never depends on its titles or its progress (UX-009): a
  // long title ends in an ellipsis; the figures keep whole items and drop the last that do not fit,
  // never cutting one; a screen reader hears both in full.
  import SportGlyph from "./SportGlyph.svelte";
  import StateMark from "./StateMark.svelte";
  import { fmtDuration } from "../durations.js";
  import { displayTitle, SPORT_LABEL } from "../words.js";
  import { doneMinutes, rowAmount, rowDistance, rowTarget, verdictWords } from "../weekView.js";
  import { sessionState } from "../status.js";

  let { session, selected = false, onopen, dayId = null } = $props();
  const status = $derived(sessionState(session));
  const verdict = $derived(verdictWords(session));
  // The time it took, when that is not what was planned (a minute either way is the plan's).
  const took = $derived.by(() => {
    const done = doneMinutes(session);
    return done != null && Math.abs(done - (session.duration_min ?? 0)) >= 1 ? done : null;
  });
  // Its time, or with none its amount (a distance); the time it took leads a done session's plan.
  const amount = $derived(fmtDuration(took ?? session.duration_min) || rowAmount(session));
  const distance = $derived(rowDistance(session));
  const target = $derived(rowTarget(session));
  const planned = $derived(took == null ? null
    : session.duration_min ? `planned ${fmtDuration(session.duration_min)}` : "not timed in the plan");
  // Planned and today's say nothing (DESIGN.md principle 3).
  const said = $derived(status.mark !== "planned" && status.mark !== "todo");
  const sport = $derived(SPORT_LABEL[session.sport] ?? SPORT_LABEL.other);
</script>

<!-- The selected band covers the whole item. -->
<div class="item" class:selected>
<button class="row" class:selected class:missed={session.status === "missed"} aria-current={selected ? "true" : undefined}
        aria-describedby={dayId ?? undefined} data-session={session.id}
        onclick={() => onopen?.(session.id)}>
  <SportGlyph sport={session.sport} size={24} bare />
  <span class="main">
    <span class="ttl"><span class="tt">{displayTitle(session.title)}</span><span class="sr">, {sport}{session.key ? ", key session" : ""}</span></span>
    <span class="meta">
      <span class="figs">
        {#if amount}<span class="amt tnum">{amount}</span>{/if}
        {#if distance}<span class="dist tnum">{distance}</span>{/if}
        {#if session.key}<span class="key" aria-hidden="true">Key</span>{/if}
        {#if planned}<span class="fact tnum">{planned}</span>{/if}
        {#if target}<span class="fact tnum">{target}</span>{/if}
        {#if verdict}<span class="vd">{verdict}</span>{/if}
      </span>
      {#if said}<span class="st {status.mark}"><StateMark mark={status.mark} />{status.label}</span>{/if}
    </span>
  </span>
  <svg class="go" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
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
  .tt { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .missed .ttl { color: var(--ink-2); }
  /* The figures, one line of whole items: what does not fit wraps to a second line that is never shown,
     so a figure is dropped whole, never cut (a cut figure reads as another number). The state keeps its
     place at the end. */
  .meta { display: flex; align-items: center; gap: var(--space-2); min-width: 0;
          font: 500 var(--fs-meta)/1.3 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .figs { flex: 1 1 auto; display: flex; flex-wrap: wrap; align-items: center; gap: 0 var(--space-2); min-width: 0;
          height: calc(var(--fs-meta) * 1.3); overflow: hidden; }
  .figs > * { flex: 0 0 auto; }
  .st { flex: 0 0 auto; margin-left: auto; display: inline-flex; align-items: center; gap: var(--space-1); font-weight: 600;
        color: var(--ink-1); }
  .st.done { color: var(--done-ink); }
  .st.partial, .st.modified { color: var(--partial); }
  .st.missed { color: var(--missed); }
  /* A dot before every figure but the first, whichever that is (an untimed row opens on its distance). */
  .figs > * + *::before { content: "·" / ""; margin-right: var(--space-2); color: var(--ink-3); }
  /* Key is a word in the line, kept whole as the state is; never a chip (DESIGN.md: chips only to choose). */
  .key { font-weight: 600; color: var(--ink-1); }
  .fact, .dist { font-variant-numeric: tabular-nums; }
  /* The training's dose, first of the figures and in ink, so the line still leads with it. */
  .amt { font-weight: 600; color: var(--ink-1); }
  .missed .amt { color: var(--ink-2); }
  .go { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2;
        stroke-linecap: round; stroke-linejoin: round; }
</style>
