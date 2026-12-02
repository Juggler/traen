<script module>
  import { fmtDate } from "../dates.js";

  const flat = (text) => String(text ?? "").replace(/\s+/g, " ").trim().toLowerCase();
  // A summary sentence names a channel's facts after its name ("Resting HR: 7-day average above
  // your usual range; …", readiness.py `_summary`).
  const FACTS = /^[^:.]+:\s*(.+?)\.?$/;

  /**
   * What the panel says under its rows: the server's summary without what the panel already shows.
   * The day read ("Latest reading, Tue 1 Dec.") stands beside the heading instead, and a sentence that
   * only names a channel's facts, each of them a row's own line, is not said twice. Every other
   * sentence (the adverse day, a channel it could not score and why, the all-clear, "No reading
   * since …") adds something and stays, word for word. Empty when nothing is left.
   */
  export function summaryShown(readiness) {
    const lines = new Set((readiness?.metrics ?? []).map((m) => flat(m.sub)).filter(Boolean));
    const repeats = (sentence) => {
      if (/^latest reading\b/i.test(sentence)) return true;
      const facts = sentence.match(FACTS)?.[1];
      return !!facts && facts.split(";").every((fact) => lines.has(flat(fact)));
    };
    const sentences = String(readiness?.summary ?? "").split(/(?<=\.)\s+/).filter((s) => s.trim());
    return sentences.filter((s) => !repeats(s.trim())).join(" ");
  }

  /** The day the panel reads, for beside its heading, when it is not today: "Latest reading Tue 1 Dec". */
  export function readingDate(readiness) {
    const day = readiness?.read_day;
    return day && day !== readiness.as_of ? `Latest reading ${fmtDate(day)}` : "";
  }
</script>

<script>
  // The overnight readings against the athlete's own range. A row's "Off range" chip marks a day
  // the week review reads as adverse, a word so the flag is never colour alone (m003 TASK-010,
  // UX-014); every line and the summary are the server's (traen/pages/dashboard/readiness.py). A
  // row whose night is not the day the panel reads is dated, and greyed when stale; the day read,
  // when it is not today, is dated beside the heading.
  let { readiness } = $props();
  const FLAG = { off_range: { word: "Off range", cls: "off" } };
  const dated = $derived(readingDate(readiness));
  const summary = $derived(summaryShown(readiness));
</script>

<section class="panel card" aria-labelledby="overnight-h">
  <div class="head">
    <h2 class="cap" id="overnight-h">Overnight</h2>
    {#if dated}<span class="when">{dated}</span>{/if}
  </div>
  <div class="rows">
    {#each readiness.metrics as m}
      <div class="row">
        <span class="label-wrap">
          <span class="lab">{m.label}</span>
          {#if m.sub}<small class="sub">{m.sub}</small>{/if}
        </span>
        <span class="val tnum" class:stale={m.stale}>
          {#if !m.stale && FLAG[m.flag]}<span class="flag {FLAG[m.flag].cls}">{FLAG[m.flag].word}</span>{/if}
          {m.value}{#if m.as_of && m.as_of !== readiness.read_day}<small> · {fmtDate(m.as_of)}</small>{/if}
        </span>
      </div>
    {/each}
  </div>
  {#if summary}<p class="sum">{summary}</p>{/if}
</section>

<style>
  .panel { padding: var(--space-4) var(--space-5) var(--space-5); }
  .head { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); margin: 0 0 var(--space-3); }
  .cap { margin: 0; font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .when { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); text-align: right; }
  .rows { display: flex; flex-direction: column; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: var(--space-4); min-height: 44px; }
  .row + .row { border-top: 1px solid var(--divider); }
  .label-wrap { display: flex; min-width: 0; flex-direction: column; gap: var(--space-1); }
  /* A row in the screen's list style (a row title, its line under it, its value), so the panel adds no
     text style of its own. */
  .lab { font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); }
  .sub { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .val { flex: 0 0 auto; display: inline-flex; align-items: center; gap: var(--space-2);
         font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .val.stale { color: var(--ink-3); }
  .val small { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .flag { font: 600 var(--fs-meta) var(--font-ui); padding: 2px var(--space-2); border-radius: var(--r-chip); }
  .flag.off { color: var(--warn); background: var(--warn-soft); }
  .sum { margin: var(--space-3) 0 0; padding-top: var(--space-3); border-top: 1px solid var(--divider);
         font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
