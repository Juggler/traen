<script>
  // The Zones sub-tab: every sport's training zones, in the metric it is
  // prescribed in AND in heart rate. The payload ships one card per
  // (sport × metric) whether or not an anchor exists, so a missing surface
  // shows what would fill it instead of quietly not being there. It is the one
  // place the thresholds are read (the Profile's overview links here), so a card
  // also says what its threshold rests on.
  import Parts from "./Parts.svelte";
  import SportGlyph from "./SportGlyph.svelte";
  import { spanLabel } from "../dates.js";

  let { profile } = $props();

  // Race order — the order a triathlon is raced and the plan lists.
  const SPORTS = [
    { id: "swim", label: "Swim" },
    { id: "bike", label: "Bike" },
    { id: "run", label: "Run" },
  ];

  const scales = $derived(profile?.zones ?? []);
  const groups = $derived(
    SPORTS.map((s) => ({ ...s, cards: scales.filter((z) => z.sport === s.id) })).filter(
      (s) => s.cards.length,
    ),
  );

  const day = (iso) => spanLabel(iso, iso, profile.today);
  // What a card's threshold rests on: the day it holds from, the FTP over body weight (over the weight the athlete
  // gave where none was measured by then, and said so), and the sport's maximum heart rate on its heart-rate card.
  function basis(z) {
    const kg = z.per_kg;
    const given = kg?.stated ? ` with the weight you gave${kg.stated_on ? ` on ${day(kg.stated_on)}` : ""}` : "";
    return [z.on && `Since ${day(z.on)}`, kg && `${kg.text}${given}`, z.max_hr && `Max HR ${z.max_hr}`].filter(Boolean);
  }
</script>

<div class="page">
  {#if !groups.length}
    <p class="serif empty">
      No training zones yet. Zones are computed from your threshold anchors, which a threshold
      test sets.
    </p>
  {:else}
    <p class="serif intro">
      Computed from your current threshold anchors. The zone names are the ones your plan
      prescribes in.
    </p>
    {#each groups as g (g.id)}
      <section class="sport">
        <h2 class="sporthead">
          <SportGlyph sport={g.id} size={17} bare />
          <span>{g.label}</span>
        </h2>
        <div class="pair">
          {#each g.cards as z (z.metric)}
            <div class="card" class:blank={!!z.unavailable}>
              <div class="caprow">
                <span class="cap">{z.metric_label}</span>
                {#if z.anchor_label}<span class="anchor tnum">{z.anchor_label}</span>{/if}
              </div>
              {#if basis(z).length || z.flags?.length}
                <div class="basis tnum">
                  {#if basis(z).length}<Parts parts={basis(z)} />{/if}
                  <!-- One chip per independent caveat. Age and trust are separate
                       facts: an anchor declared yesterday is fresh AND untrusted,
                       and only one of those means "go retest it". -->
                  {#each z.flags ?? [] as f (f.label)}<span class="flag">{f.label}</span>{/each}
                </div>
              {/if}

              {#if z.unavailable}
                <p class="hint serif">{z.unavailable}</p>
              {:else}
                <div class="scale" aria-hidden="true">
                  {#each z.zones as zn (zn.name)}
                    <span class="seg t{zn.tone}" title={zn.label}></span>
                  {/each}
                </div>
                <div class="ztable">
                  {#each z.zones as zn (zn.name)}
                    <div class="zrow">
                      <span class="zc"><span class="zsw t{zn.tone}"></span><span class="zcode">{zn.name}</span></span>
                      <span class="zname"><span class="ztxt">{zn.label}</span></span>
                      <span class="zpct tnum">{zn.pct_range}</span>
                      <span class="zabs tnum">{zn.abs_range ?? ""}</span>
                    </div>
                  {/each}
                </div>
                {#each z.flags ?? [] as f (f.label)}
                  <p class="hint serif caveat">{f.detail}</p>
                {/each}
                {#if z.note}<p class="hint serif">{z.note}</p>{/if}
              {/if}
            </div>
          {/each}
        </div>
      </section>
    {/each}
  {/if}
</div>

<style>
  /* width: 100% pins this flex-item page root to its container — see
     Today.svelte .page for the full rationale. */
  .page { width: 100%; max-width: 1040px; margin: 0 auto; }
  .empty { padding: 40px; max-width: 44ch; }
  .intro { margin: 0 0 16px; font-size: 13px; color: var(--ink-2); max-width: 62ch; }

  .sport { margin-bottom: 22px; }
  /* A sport's heading is a module's (SectionHeader's rule), with its glyph. */
  .sporthead { display: flex; align-items: center; gap: var(--space-2); margin: 0 0 var(--space-3);
               font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .pair { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

  .card { padding: 16px; }
  /* A zone that cannot be drawn yet: a recessed panel, not a raised card. */
  .card.blank { background: var(--surface-2); box-shadow: none; }

  /* The threshold leads the card, beside the metric's name; what it rests on and its caveats stand under it. */
  .caprow { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 0 var(--space-2); }
  .anchor { font: 700 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-0); }
  .basis { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-1) var(--space-2); margin-top: 2px;
           font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  /* Amber, never oxblood: a caveat is "keep an eye on it", not a training mark. */
  .flag { font: 600 var(--fs-meta)/1.4 var(--font-ui); white-space: nowrap;
          color: var(--warn); background: var(--warn-soft); border-radius: var(--r-chip); padding: 2px var(--space-2); }
  .hint { margin: 10px 0 0; font-size: 12px; color: var(--ink-3); }
  /* A caveat outranks the how-to-read note — it is the one the athlete must act on. */
  .caveat { color: var(--ink-2); }
  .card.blank .hint { margin: var(--space-2) 0 0; color: var(--ink-2); max-width: 52ch; }

  /* zone scale bar */
  .scale { display: flex; gap: 3px; height: 10px; margin: var(--space-3) 0; }
  .seg { flex: 1; border-radius: 2px; background: var(--zc); }

  /* One grid for the whole table so the chip column self-sizes to the longest
     name ("Endurance" in the swim set, "Z5a" elsewhere) and every row still
     lines up — rows are display:contents and the cells carry the rule. */
  .ztable { display: grid; grid-template-columns: auto 1fr auto auto; }
  .zrow { display: contents; }
  /* The row rule is drawn on the CELLS, which means two things: they must touch
     horizontally (column spacing is cell padding, never a grid gap) and they
     must stretch to a common height (each centres its own content, rather than
     the grid centring cells of different heights). Break either and the rule
     comes apart into four offset dashes. */
  .zrow > * { display: flex; align-items: center; min-width: 0;
              padding: 7px 5px; border-bottom: 1px solid var(--divider); }
  .zrow > *:first-child { padding-left: 0; }
  .zrow > *:last-child { padding-right: 0; }
  .zrow:last-child > * { border-bottom: none; }

  /* A zone's mark: a solid swatch in the zone's colour beside its name in ink, as the scale above
     and every chart draw it; not a chip, which on these screens only chooses (DESIGN.md). */
  .zc { gap: var(--space-2); }
  .zsw { width: 8px; height: 8px; border-radius: 2px; flex: none; background: var(--zc); }
  .zcode { font: 700 var(--fs-caption) var(--font-ui); letter-spacing: 0.02em; color: var(--ink-0); white-space: nowrap; }
  /* Intensity RANK, not row index — Z5a/Z5b share Z5's tone, and the swim's
     "Threshold" band takes Z4's, so one colour means one intensity across
     tables of five, six and seven bands. */
  .t1 { --zc: var(--z1); } .t2 { --zc: var(--z2); } .t3 { --zc: var(--z3); }
  .t4 { --zc: var(--z4); } .t5 { --zc: var(--z5); } .t6 { --zc: var(--z6); }

  .ztxt { font: 600 13px var(--font-ui); color: var(--ink-1);
          min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .zpct { justify-content: flex-end; font: 500 11px var(--font-ui); color: var(--ink-3); white-space: nowrap; }
  .zabs { justify-content: flex-end; font: 700 12px var(--font-ui); color: var(--ink-1); white-space: nowrap; }

  @media (min-width: 721px) {
    .pair { display: grid; grid-template-columns: 1fr 1fr; align-items: start; }
  }
  /* Narrow phones: the percentages are reference, the absolutes are what you
     train to — the anchor and the note still carry the basis. */
  @media (max-width: 480px) {
    .ztable { grid-template-columns: auto 1fr auto; }
    .zpct { display: none; }
  }
</style>
