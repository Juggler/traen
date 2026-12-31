<script>
  // The week's seven days, Monday first (m003 UX-009): each day's date beside what it holds, the
  // planned sessions, then the activities no session matched, then the standing commitments; a
  // day with none of them is a rest day. Today is marked by its band and its word, and a screen
  // reader hears each day in words. Rows stay compact so a nine-session week fits a 375 × 812
  // phone without scrolling. In a week with nothing planned (`unplanned`), an empty day reads "Not
  // planned" rather than "Rest": nobody has decided it is a rest day. A day planned over the time the
  // athlete has, or in a sport closed to them then, says so under what it holds, in plain words.
  import SessionRow from "./SessionRow.svelte";
  import CommitmentRow from "./CommitmentRow.svelte";
  import UnplannedRow from "./UnplannedRow.svelte";
  import { weekDays } from "../weekView.js";
  import { unbroken } from "../words.js";

  let { week, today, onopen, unplanned = false } = $props();
  const uid = $props.id();
  const days = $derived(weekDays(week, today));
  const restWord = $derived(unplanned ? "Not planned" : "Rest");
</script>

<ol class="days" aria-label="Days of the week">
  {#each days as day (day.iso)}
    <li class="day" class:today={day.isToday} class:rest={day.rest} id={day.isToday ? "cal-today" : undefined}
        data-day={day.iso}>
      <span class="sr" id="{uid}-{day.iso}">{day.isToday ? "Today, " : ""}{day.weekday} {day.num} {day.month}{day.rest ? (unplanned ? ", not planned" : ", rest day") : ""}</span>
      <span class="dd" aria-hidden="true">
        <span class="dw">{day.isToday ? "Today" : day.dow}</span>
        <span class="dn tnum">{day.num}</span>
      </span>
      <div class="items">
        {#each day.sessions as s (s.id)}<SessionRow session={s} {onopen} dayId="{uid}-{day.iso}" />{/each}
        {#each day.unplanned as u (u.activity_key ?? `${u.date}:${u.sport}:${u.duration_min}`)}<UnplannedRow activity={u} dayId="{uid}-{day.iso}" />{/each}
        {#each day.commitments as c (`${c.date}:${c.commitment_id ?? c.label}`)}<CommitmentRow commitment={c} />{/each}
        {#if day.rest}<span class="restm" aria-hidden="true">{restWord}</span>{/if}
        {#each day.outside as line (line)}<p class="outside tnum">{unbroken(line)}</p>{/each}
      </div>
    </li>
  {/each}
</ol>

<style>
  .days { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .day { position: relative; display: flex; align-items: flex-start; gap: var(--space-1); min-width: 0;
         padding: 0; border-radius: var(--r-inner); }
  .day + .day::before { content: ""; position: absolute; top: 0; left: var(--space-2); right: var(--space-2);
                        border-top: 1px solid var(--divider); }
  /* Today: a quiet band and its word in place of the weekday; no orange, which belongs to the action. */
  .day.today { background: var(--surface-2); }
  .day.today::before, .day.today + .day::before { display: none; }
  /* The date beside the day's training, quieter than it: the training carries the hierarchy. */
  .dd { flex: 0 0 40px; display: flex; flex-direction: column; align-items: center; justify-content: center;
        min-height: 44px; }
  .dw { font: 500 var(--fs-caption)/1.2 var(--font-ui); color: var(--ink-2); }
  .dn { font: 600 var(--fs-ui)/1.15 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-1); }
  .today .dw { font-weight: 700; color: var(--ink-0); }
  /* On the band, the two words whose colour misses 4.5:1 there take ink: the mark keeps the colour. */
  .day.today :global(.st.partial), .day.today :global(.st.modified) { color: var(--ink-1); }
  .rest .dd { min-height: 32px; }
  .items { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .restm { display: flex; align-items: center; min-height: 32px; padding: 0 var(--space-2);
           font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-3); }
  .outside { margin: 0; padding: 0 var(--space-2) var(--space-1); font: 600 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-1);
             overflow-wrap: anywhere; }
</style>
