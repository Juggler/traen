<script>
  // The week at a glance on Today (m003 TASK-010; UX-011, UX-014): a bar per day, as tall as its
  // time (planned, or what a done session took) and filled by whether it was done, with the day's
  // time under it and its state as a shape as well as a colour. Each key session is a dot in ink over its day (two on a
  // day of two, so the dots add up to the legend's count: the design critic of 2026-12-02); today is the one highlighted
  // column. A screen reader hears each day in words. A day whose sessions have no minutes yet (a
  // swim planned by distance before a CSS was set) is drawn outlined, as the intensity profile
  // draws a step it cannot time, never as a rest day.
  //
  // A day's value is its time: what a done session took, else what is planned. A day holds what
  // its rows hold: its planned sessions, an activity no session matched (training
  // done, drawn done) and a standing commitment the athlete expects (drawn outlined, "expected").
  // Only a day with none of them is a rest day. A day part done and part still to do (today, between
  // its sessions) splits its bar: the time done filled from the foot in its state's colour, the rest
  // drawn to do above it, and a screen reader hears both times.
  //
  // `compact` is the Week screen's profile of the shown week, under its figures: the same bars on a
  // shorter track, each day's time under its bar (DESIGN.md: the minutes beside the marks) in the
  // quiet ink, with its state's mark in colour, and no key dots and no legend. The rows under it say
  // Key and each state in words, and the week's figures above say the unit, so the legend read as
  // clutter and the dot as a second look for Key (the design critic of 2026-12-03). Today's full
  // strip, with no rows under it, keeps its legend of colours, which counts the key sessions at the key
  // dot; its "h:mm per day" went, as on Week: the figures above it say the unit (the audit of 2026-12-03).
  // Today's column is its letter, in the accent: the one highlighted mark (UX-001); an outline round
  // the column was the loudest mark on the card. `label` names the strip for a screen reader, which
  // hears each day whole.
  import { addDays, DOW_LONG } from "../dates.js";
  import { fmtDuration, hhmm } from "../durations.js";
  import { dayStatus, isExecuted } from "../status.js";
  import { doneMinutes, weekFigures } from "../weekView.js";
  import { count } from "../words.js";

  let { week, today, compact = false, label = "This week, day by day" } = $props();

  const LETTER = ["M", "T", "W", "T", "F", "S", "S"];
  const STATE = { done: "done", partial: "partly done", modified: "done, modified", missed: "missed, planned time",
                  pending: "to do", expected: "expected" };

  const days = $derived.by(() => {
    const out = [];
    const on = (rows, iso) => (rows ?? []).filter((r) => r.date === iso);
    // A done session counts the time it took, as its row and the week's "Trained" do; any other row
    // its planned (or expected, or recorded) minutes.
    const minutes = (rows) => rows.reduce((a, r) => a + (doneMinutes(r) ?? r.duration_min ?? 0), 0);
    for (let i = 0; i < 7; i++) {
      const iso = addDays(week.start_date, i);
      const ss = on(week.sessions, iso);
      const uu = on(week.unplanned, iso);
      const cc = on(week.commitments, iso);
      // A mixed day (a completed swim, a strength session not done) reads as "partial", not a
      // flat "missed" — see dayStatus in status.js. A day with only an unplanned activity was
      // trained; a day with only a commitment is expected.
      const status = ss.length ? dayStatus(ss) : uu.length ? "done" : cc.length ? "expected" : "rest";
      const dur = minutes(ss) + minutes(uu) + minutes(cc);
      // Still to do with some of it done: the done part's time and the state its sessions fold to.
      const doneRows = ss.filter((s) => isExecuted(s.status));
      const doneDur = status === "pending" ? minutes(doneRows) + minutes(uu) : 0;
      const split = doneDur > 0 && doneDur < dur;
      out.push({
        i, iso, dur, isToday: iso === today,
        rest: !ss.length && !uu.length && !cc.length, status, keys: ss.filter((s) => s.key).length,
        unplanned: uu.length > 0, standing: cc.length > 0,
        split, doneDur: split ? doneDur : 0, doneStatus: split ? (doneRows.length ? dayStatus(doneRows) : "done") : null,
      });
    }
    return out;
  });
  const maxDur = $derived(Math.max(1, ...days.map((d) => d.dur)));
  const pct = (d) => (d.rest ? 0 : d.dur > 0 ? Math.max(8, Math.round((d.dur / maxDur) * 100)) : 30);
  // The done part's share of a split bar, kept visible however small.
  const donePct = (d) => Math.min(92, Math.max(8, Math.round((d.doneDur / d.dur) * 100)));
  const spoken = (d) => [
    DOW_LONG[d.i], d.isToday ? "today" : null, d.rest ? "rest" : fmtDuration(d.dur) || "time not set",
    d.rest ? null : d.split ? `${fmtDuration(d.doneDur)} ${STATE[d.doneStatus]}, ${fmtDuration(d.dur - d.doneDur)} to do`
      : STATE[d.status],
    d.keys > 1 ? count(d.keys, "key session") : d.keys ? "key session" : null, d.unplanned ? "an unplanned activity" : null,
    d.standing ? "a standing commitment" : null,
  ].filter(Boolean).join(", ");
  // Only the states this week has, a split bar's done part among them.
  const legend = $derived(
    [
      { k: "done", label: "Done" },
      { k: "partial", label: "Partly done" },
      { k: "modified", label: "Modified" },
      { k: "missed", label: "Missed" },
      { k: "pending", label: "To do" },
    ].filter((e) => days.some((d) => !d.rest && (d.status === e.k || d.doneStatus === e.k))),
  );
  const anyKey = $derived(days.some((d) => d.keys));
  const keyCount = $derived(weekFigures(week).key);
  const anyUntimed = $derived(days.some((d) => !d.rest && !d.dur));
  const anyExpected = $derived(days.some((d) => d.status === "expected"));
</script>

{#snippet mark(status)}
  {#if status === "done"}<svg class="st" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5 5 9l4.5-6" /></svg>
  {:else if status === "missed"}<svg class="st" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 3l6 6M9 3 3 9" /></svg>
  {:else if status === "partial"}<svg class="st half" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4" /><path d="M6 2a4 4 0 0 1 0 8z" /></svg>
  {:else if status === "modified"}<svg class="st" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.6" /><path d="M4 6.2l1.5 1.5 2.6-2.9" /></svg>{/if}
{/snippet}

<ul class="strip" class:compact aria-label={label}>
  {#each days as d (d.iso)}
    <li class="col" class:today={d.isToday}>
      <span class="sr">{spoken(d)}</span>
      <span class="track" aria-hidden="true">
        {#if d.rest}<span class="restbar"></span>{:else}
          {#if d.keys && !compact}<span class="kdots">{#each Array(d.keys) as _, k (k)}<span class="kdot"></span>{/each}</span>{/if}
          {#if d.split}
            <span class="bar split" style="height:{pct(d)}%">
              <span class="part pending"></span><span class="part {d.doneStatus}" style="height:{donePct(d)}%"></span>
            </span>
          {:else}
            <span class="bar {d.status}" class:unknown={!d.dur || d.status === "expected"} style="height:{pct(d)}%"></span>
          {/if}
        {/if}
      </span>
      <span class="time tnum {d.rest ? '' : d.status}" aria-hidden="true">
        {#if !d.rest}{@render mark(d.status)}{/if}{d.rest ? "Rest" : d.dur ? hhmm(d.dur) : "–"}
      </span>
      <span class="letter" class:tnow={d.isToday} aria-hidden="true">{LETTER[d.i]}</span>
    </li>
  {/each}
</ul>
{#if !compact}
  <p class="legend" aria-hidden="true">
    {#each legend as e (e.k)}<span class="lg"><span class="lgdot {e.k}"></span>{e.label}</span>{/each}
    {#if anyUntimed}<span class="lg"><span class="lgdot untimed"></span>No planned time</span>{/if}
    {#if anyExpected}<span class="lg"><span class="lgdot untimed"></span>Standing, expected</span>{/if}
    {#if anyKey}<span class="lg"><span class="kdot"></span>{count(keyCount, "key session")}</span>{/if}
  </p>
{/if}
<!-- The legend is drawn for the eye; the key sessions' count is said once in words. -->
{#if !compact && anyKey}<p class="sr">{count(keyCount, "key session")} this week</p>{/if}

<style>
  .strip { list-style: none; margin: 0; padding: 0; display: flex; gap: var(--space-1); }
  .col { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: var(--space-1);
         padding: var(--space-1) 0; }
  /* Today: the chart's one highlighted mark (UX-001) is its letter, in the accent and bold. No tint
     behind it, so a bar still to do keeps its 3:1 against the card (UX-014). */
  /* The bars rise in the 56 px under 8 px of headroom, where a key day's dot sits clear of the tallest bar. */
  .track { position: relative; box-sizing: content-box; height: 56px; padding-top: var(--space-2); width: 100%; display: flex;
           align-items: flex-end; justify-content: center; }
  /* Bar height = the day's planned minutes; fill = whether it was done. */
  .bar { width: 64%; border-radius: var(--r-bar) var(--r-bar) 0 0; background: var(--pending-bar); }
  .bar.done { background: var(--done); }
  .bar.partial { background: var(--partial); }
  /* A missed day is outlined at its planned height: time that was planned, not done. */
  .bar.missed { background: transparent; border: 1.5px dashed var(--missed); border-bottom: none; }
  .bar.modified { background: var(--partial); }
  .bar.unknown { background: transparent; border: 1.5px dashed var(--border-control); border-bottom: none; }
  /* Part done, part to do: the done part from the foot, the rest above it, a hairline of the card between. */
  .bar.split { display: flex; flex-direction: column; gap: 2px; background: none; }
  .part { display: block; flex: 0 0 auto; }
  .part.pending { flex: 1 1 auto; border-radius: var(--r-bar) var(--r-bar) 0 0; background: var(--pending-bar); }
  .part.done { background: var(--done); }
  .part.partial, .part.modified { background: var(--partial); }
  .restbar { width: 60%; height: 0; border-top: 1.5px dashed var(--border-2); }
  .kdot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--ink-0); flex: 0 0 auto; }
  .kdots { position: absolute; top: 0; left: 50%; transform: translateX(-50%); display: inline-flex; gap: 3px; }
  /* One line high, whatever it holds, so the day letters stay on one line. */
  .time { display: inline-flex; align-items: center; gap: 2px; height: 16px; font: 600 var(--fs-caption)/1 var(--font-ui);
          color: var(--ink-1); white-space: nowrap; }
  .time.done { color: var(--done-ink); }
  .time.partial { color: var(--partial); }
  .time.missed { color: var(--missed); }
  .time.modified { color: var(--partial); }
  .st { width: 10px; height: 10px; flex: 0 0 auto; fill: none; stroke: currentColor; stroke-width: 1.8;
        stroke-linecap: round; stroke-linejoin: round; }
  .st.half path { fill: currentColor; stroke: none; }
  .letter { font: 600 var(--fs-meta)/1 var(--font-ui); color: var(--ink-2); }
  /* Compact (Week): the bars on a shorter track, room enough that a 15-minute day still reads as a
     bar (a 16 px track drew it as a hairline: the design critic of 2026-12-03); the time in the quiet
     ink, its mark keeping its state's colour; the letters. */
  .compact .col { gap: 2px; padding: 1px 0; }
  .compact .track { height: 28px; padding-top: 0; }
  .compact .time { height: var(--fs-meta); color: var(--ink-2); }
  .compact .time.done .st { color: var(--done-ink); }
  .compact .time.partial .st, .compact .time.modified .st { color: var(--partial); }
  .compact .time.missed .st { color: var(--missed); }
  .compact .letter { font-size: var(--fs-caption); }
  .letter.tnow { color: var(--accent-text); font-weight: 700; }
  /* One line on a phone where the week's states allow ("Done · To do · 5 key sessions"),
     wrapping rather than cut where they do not. */
  .legend { display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-2); margin: var(--space-2) 0 0;
            padding-top: var(--space-2); border-top: 1px solid var(--divider); }
  .lg { display: inline-flex; align-items: center; gap: var(--space-1); font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2);
        white-space: nowrap; }
  .lgdot { width: 8px; height: 8px; border-radius: calc(var(--r-bar) / 2); background: var(--pending-bar); }
  .lgdot.done { background: var(--done); }
  .lgdot.partial { background: var(--partial); }
  .lgdot.missed { background: transparent; border: 1.5px dashed var(--missed); }
  .lgdot.modified { background: var(--partial); }
  .lgdot.untimed { background: transparent; border: 1.5px dashed var(--border-control); }
</style>
