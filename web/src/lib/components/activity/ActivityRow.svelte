<script>
  // One recorded activity as a list row, on Today's recent activities and the Activities list
  // (#/activities), opening the session it completed or, with none, its own page: its sport, its title (its sport's name when it has none, as the activity's own page
  // titles it: "Other"), its day (with the year when it is not this one) and its time and distance,
  // one tap from the activity. Its numbers ride the date line, so a real title keeps the row's width
  // (Today's rows had them in a column of their own, which squeezed the title to two cut lines: the
  // redesign of 2026-12-02). `detail` is the Activities list's: it adds the load, "≈" before an
  // estimated one as before an estimated distance (it was an amber chip, then "(est.)" on most rows:
  // DESIGN.md keeps chips to choosing), and on a wide screen gives the
  // numbers their own column. It keeps the list's own
  // measure, so the date line holds them on a 375 px phone.
  import SportGlyph from "../SportGlyph.svelte";
  import { openActivity } from "../../activityNav.svelte.js";
  import { openSession } from "../../sessionNav.svelte.js";
  import { fmtDate, localToday } from "../../dates.js";
  import { fmtDuration } from "../../durations.js";
  import { capitalised } from "../../words.js";

  let { activity: a, detail = false } = $props();

  const thisYear = localToday().slice(0, 4);
  // `date` is the athlete's day the server dates the activity by; the UTC date sliced
  // off `started_at` put a session after local midnight on the day before (BH-61).
  const day = $derived(fmtDate(a.date, { year: a.date.slice(0, 4) !== thisYear }));
  const sub = $derived(
    [fmtDuration(a.duration_min) || null,
     a.distance_km != null ? `${a.distance_km.toFixed(1)} km` : null,
     detail && a.load_score != null ? `${a.estimated_load ? "≈ " : ""}${Math.round(a.load_score)} load` : null,
    ].filter(Boolean).join(" · "));
</script>

<button class="row" class:detail onclick={() => (a.session_id ? openSession(a.session_id) : openActivity(a.key))} title={a.title ?? a.sport}>
  <SportGlyph sport={a.sport} size={detail ? 38 : 34} />
  <span class="main">
    <span class="ttl">{a.title || capitalised(a.sport)}</span>
    <span class="date tnum">{day}{#if sub}<span class="inl">{` · ${sub}`}</span>{/if}</span>
  </span>
  {#if detail && sub}<span class="sub tnum">{sub}</span>{/if}
  <svg class="go" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
</button>

<style>
  .row { display: flex; align-items: center; gap: var(--space-3); width: 100%; min-height: 56px; text-align: left; cursor: pointer;
         background: none; border: none; padding: var(--space-2) 0; }
  .row:not(:first-child) { border-top: 1px solid var(--divider); }
  .row:hover .ttl { text-decoration: underline; }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-tag); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .ttl { font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .date { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .detail .inl { display: none; }
  .sub { font: 500 var(--fs-small) var(--font-ui); color: var(--ink-1); flex: 0 0 auto; }
  .go { width: 18px; height: 18px; flex: 0 0 auto; fill: none; stroke: var(--ink-2); stroke-width: 2;
        stroke-linecap: round; stroke-linejoin: round; }
  /* The Activities list's measure: 4 px inside its card's 16 px, a 38 px glyph and a 16 px arrow, and
     on a phone a 12 px date line, which carries the numbers there. */
  .detail { padding: 9px 4px; }
  .detail .go { width: 16px; height: 16px; }
  @media (max-width: 560px) {
    .detail .inl { display: inline; }
    .detail .sub { display: none; }
    .detail .date { font-size: var(--fs-caption); }
  }
</style>
