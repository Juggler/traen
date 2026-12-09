<script module>
  import { fmtDate } from "../dates.js";

  /**
   * What the panel says under its figures, one line for each sentence of the server's summary (each
   * channel's own, readiness.py `_summary`), less the day read ("Latest reading, Tue 1 Dec."), which
   * stands beside the heading instead. A channel's line is split at its name, "Resting HR: 7-day
   * average above your usual range." into { name: "Resting HR", text: "7-day average …" }; any other
   * sentence (the all-clear, "No reading since …") is text alone. Empty when nothing is left.
   */
  export function summaryLines(readiness) {
    const sentences = String(readiness?.summary ?? "").split(/(?<=\.)\s+/).map((s) => s.trim()).filter(Boolean);
    return sentences
      .filter((s) => !/^latest reading\b/i.test(s))
      .map((s) => {
        const m = s.match(/^([^:.]+):\s*(.+)$/);
        return m ? { name: m[1], text: m[2] } : { name: null, text: s };
      });
  }

  /** A served value as its figure and its unit: "62 ms" is 62 and ms, "7:30 h" 7:30 and h, a sleep score
   *  "82/100" 82 and /100; a value with no number leading stays whole. */
  export function figureParts(value) {
    const m = String(value ?? "").match(/^([\d.,:]+)\s*(.*)$/);
    return m ? { num: m[1], unit: m[2] || null } : { num: String(value ?? ""), unit: null };
  }

  /** The server's illness line ("Ill since Tue 8 Dec", "Ill 8–11 Dec") as a line led by its first word,
   *  set as a channel's name is, so it reads beside the channels' lines; null with none. */
  export function illnessLine(readiness) {
    const said = String(readiness?.illness ?? "").trim();
    if (!said) return null;
    const at = said.indexOf(" ");
    return at > 0 ? { name: said.slice(0, at), text: said.slice(at + 1) } : { name: said, text: "" };
  }

  /** The day the panel reads, for beside its heading, when it is not today: "Latest reading Tue 1 Dec". */
  export function readingDate(readiness) {
    const day = readiness?.read_day;
    return day && day !== readiness.as_of ? `Latest reading ${fmtDate(day)}` : "";
  }
</script>

<script>
  // The overnight readings against the athlete's own range: three figures in one row, each with its
  // label under it, as every set of key figures is (DESIGN.md, "Figures lead"; the redesign of
  // 2026-12-02: three rows of a label and a line beside a figure read as a form). What each reading
  // says is the summary under them, the server's words (traen/pages/dashboard/readiness.py). "Off range"
  // in words under a label marks a day the week review reads as adverse, so the flag is never colour
  // alone and never a chip (m003 TASK-010, UX-014). A figure whose night is not the day the panel reads
  // is dated under its label, and greyed when stale; the day read, when it is not today, is dated beside
  // the heading. A recorded illness the 7-day readings hold leads the lines under the figures, dated, as
  // the server words it (D219): a fact beside the readings, never a mark, a chip or advice.
  import FigureBlock from "./FigureBlock.svelte";

  let { readiness } = $props();
  const FLAG = { off_range: "Off range" };
  const dated = $derived(readingDate(readiness));
  const lines = $derived(summaryLines(readiness));
  const ill = $derived(illnessLine(readiness));
</script>

<section class="panel card" aria-labelledby="overnight-h">
  <div class="head">
    <h2 class="cap" id="overnight-h">Overnight</h2>
    {#if dated}<span class="when">{dated}</span>{/if}
  </div>
  <ul class="figs">
    {#each readiness.metrics as m (m.key)}
      {@const fig = figureParts(m.value)}
      {@const flag = m.stale ? null : FLAG[m.flag]}
      {@const day = m.as_of && m.as_of !== readiness.read_day ? fmtDate(m.as_of) : null}
      <li class="m" class:stale={m.stale}>
        <FigureBlock value={fig.num} unit={fig.unit} caption={m.label} size="normal" />
        {#if flag}<span class="note flag">{flag}</span>{/if}
        {#if day}<span class="note">{day}</span>{/if}
      </li>
    {/each}
  </ul>
  {#if lines.length || ill}
    <ul class="sum">
      {#if ill}<li class="ill"><span class="who">{ill.name}</span>{" "}{ill.text}</li>{/if}
      {#each lines as line}<li>{#if line.name}<span class="who">{line.name}:</span>{" "}{/if}{line.text}</li>{/each}
    </ul>
  {/if}
</section>

<style>
  .panel { padding: var(--space-4) var(--space-5) var(--space-5); }
  /* The heading's row is the other cards' (Today's week): 44 px, its date beside it. */
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px;
          margin: 0 0 var(--space-2); }
  .cap { margin: 0; font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .when { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); text-align: right; }
  /* One row of equal columns, so the three figures start on the same three lines every morning. */
  .figs { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: var(--space-3);
          margin: 0; padding: 0; list-style: none; }
  .m { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  .m.stale :global(.nv) { color: var(--ink-3); }
  .note { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .note.flag { font-weight: 600; color: var(--warn); }
  /* The figures' explanation under a hairline: a line for each channel, its name first, so the second
     channel never starts in the middle of a line. */
  .sum { margin: var(--space-4) 0 0; padding: var(--space-3) 0 0; border-top: 1px solid var(--divider); list-style: none;
         font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
  .sum li + li { margin-top: var(--space-1); }
  .who { font-weight: 600; color: var(--ink-0); }
</style>
