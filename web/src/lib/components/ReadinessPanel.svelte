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

  /** A served value as its figure and its unit: "62 ms" is 62 and ms, "7:30 h" 7:30 and h, a sleep score
   *  "82/100" 82 and /100; a value with no number leading stays whole. */
  export function figureParts(value) {
    const m = String(value ?? "").match(/^([\d.,:]+)\s*(.*)$/);
    return m ? { num: m[1], unit: m[2] || null } : { num: String(value ?? ""), unit: null };
  }

  /** The day the panel reads, for beside its heading, when it is not today: "Latest reading Tue 1 Dec". */
  export function readingDate(readiness) {
    const day = readiness?.read_day;
    return day && day !== readiness.as_of ? `Latest reading ${fmtDate(day)}` : "";
  }
</script>

<script>
  // The overnight readings against the athlete's own range. Each row leads with its figure, set in
  // the display face with its unit smaller, as every key figure is (the redesign of 2026-12-02: the
  // label was as loud as the value). "Off range" in words before the figure marks a day the week
  // review reads as adverse, so the flag is never colour alone and never a chip (m003 TASK-010,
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
      {@const fig = figureParts(m.value)}
      <div class="row">
        <span class="label-wrap">
          <span class="lab">{m.label}</span>
          {#if m.sub}<small class="sub">{m.sub}</small>{/if}
        </span>
        <span class="val" class:stale={m.stale}>
          {#if !m.stale && FLAG[m.flag]}<span class="flag {FLAG[m.flag].cls}">{FLAG[m.flag].word}</span>{/if}
          <span class="num tnum">{fig.num}</span>{#if fig.unit}<span class="unit">{fig.unit}</span>{/if}{#if m.as_of && m.as_of !== readiness.read_day}<small> · {fmtDate(m.as_of)}</small>{/if}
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
  /* The figure sits on the last line's baseline at its left: the label's, or its line's when it has one. */
  .row { display: flex; justify-content: space-between; align-items: last baseline; gap: var(--space-4);
         padding: var(--space-3) 0; }
  .row + .row { border-top: 1px solid var(--divider); }
  .label-wrap { display: flex; min-width: 0; flex-direction: column; gap: var(--space-1); }
  /* The label and its line in the label role, quieter than the figure beside them. */
  .lab { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .sub { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .val { flex: 0 0 auto; display: inline-flex; align-items: baseline; gap: var(--space-1); color: var(--ink-0);
         white-space: nowrap; }
  /* The `font` shorthand resets font-variant-numeric, so the tabular digits come after it. */
  .num { font: 700 var(--fs-figure-sm)/1 var(--font-display); font-stretch: var(--display-stretch);
         font-variant-numeric: tabular-nums; }
  /* The units hold one width, so the three figures end on one edge. */
  .unit { min-width: 2.2em; font: 500 var(--fs-small) var(--font-ui); color: var(--ink-2); }
  .val.stale .num { color: var(--ink-3); }
  .val small { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .flag { font: 600 var(--fs-meta) var(--font-ui); margin-right: var(--space-2); }
  .flag.off { color: var(--warn); }
  /* Its hairline is the rows' own, at the same distance under the last figure. */
  .sum { margin: 0; padding-top: var(--space-3); border-top: 1px solid var(--divider);
         font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
