<script>
  // Profile's Injuries and illnesses: what the coach keeps of each and the rules it sets for the training (`ProfileInjury`,
  // traen/pages/dashboard/profile.py), the builder's order: active, monitored, then resolved. A row says what it is, its
  // state and its days, and the rules it holds; it opens in place to the coach's note and the rules in full. Nothing here
  // is changed by the athlete: the card says whom to go to (the owner ruled out health forms, D5).
  import OpenRow from "./OpenRow.svelte";
  import ProfileCard from "./ProfileCard.svelte";
  import { MON, spanLabel } from "../dates.js";
  import { routeHash } from "../routes.js";
  import { asLine, capitalised, noteParagraphs, ruleName } from "../words.js";

  /** `injuries`: `ProfileInjury` each; `today`: the athlete's day. */
  let { injuries, today } = $props();
  const uid = $props.id();
  let open = $state(null); // the one that is open, by its id

  const KIND = { injury: "Injury", illness: "Illness" };
  const STATE = { active: "Active", monitoring: "Monitoring", resolved: "Resolved" };

  const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
  const ISO_MONTH = /^(\d{4})-(\d{2})$/;
  const day = (iso) => spanLabel(iso, iso, today);
  /** A day as stored: a day, a month, or the words the athlete gave; nothing for one not stated. */
  function dayText(value) {
    if (!value || value === "not stated") return null;
    const month = ISO_MONTH.exec(value);
    return ISO_DAY.test(value) ? day(value) : month ? `${MON[month[2] - 1]} ${month[1]}` : value;
  }
  /** From its onset to its last day with symptoms (D221): "since 2 Mar", "10–13 Feb 2025", "until 13 Feb 2025". */
  function days({ onset, ended }) {
    const [from, to] = [dayText(onset), dayText(ended)];
    if (from && to) return ISO_DAY.test(onset) && ISO_DAY.test(ended) ? spanLabel(onset, ended, today) : `${from} to ${to}`;
    return from ? `since ${from}` : to ? `until ${to}` : null;
  }
  const partsOf = (inj) => [KIND[inj.kind] ?? capitalised(inj.kind), STATE[inj.status] ?? capitalised(inj.status), days(inj)];
</script>

<ProfileCard title="Injuries and illnesses" id="{uid}-name">
  {#if injuries.length}
    <ul class="rows" aria-labelledby="{uid}-name">
      {#each injuries as inj (inj.id)}
        {@const rules = inj.rules ?? []}
        <OpenRow id="{uid}-by-{inj.id}" controls="{uid}-open-{inj.id}" open={open === inj.id}
                 ontoggle={() => (open = open === inj.id ? null : inj.id)} name={capitalised(inj.location)} parts={partsOf(inj)}
                 note={rules.map((rule) => ruleName(rule.title))} quiet={inj.status === "resolved"}>
          {#each noteParagraphs(inj.note) as p, i (i)}<p class="said">{p}</p>{/each}
          {#each rules as rule (rule.id)}
            <div class="rule">
              <h3>{ruleName(rule.title)}</h3>
              <p class="said">{asLine(rule.limit)}</p>
            </div>
          {/each}
          <a class="more" href={routeHash({ kind: "profile", sub: "memory", at: inj.id })}>More about it in Memory<span aria-hidden="true">{" →"}</span></a>
        </OpenRow>
      {/each}
    </ul>
  {/if}
  <p class="hint" class:gap={injuries.length}>{injuries.length ? "Kept by your coach. Tell it when something changes." : "None on record. Tell your coach when something hurts or you are ill."}</p>
</ProfileCard>

<style>
  h3 { margin: 0 0 2px; font: 600 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .said { margin: 0; font: 400 var(--fs-small)/1.5 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; white-space: pre-line; }
</style>
