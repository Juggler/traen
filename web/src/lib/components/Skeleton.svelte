<script>
  // Loading placeholder: shapes of the screen that is coming instead of a bare "Loading…" line.
  // It holds still: motion only orients (UX-015), and a pulse for as long as loading lasts does not.
  // `kind` matches the page being loaded so nothing jumps when it lands: "today" is Today's
  // hero and cards, in its centred column (m003 UX-017); "week" is the Week screen's heading, the
  // week's card (figures beside the photo's corner, then the seven-day profile) and its seven days; "session" is an opened session's card, with its larger photo,
  // figures and profile, then its structure; "chart" is the Stats screen: its bar and its cards, one
  // on a phone and side by side on a wide screen. The wide shape is the grid's Small size whichever
  // size the athlete keeps: the kept size is read by Stats' own code, never in the first load (ARCH-017).
  // "grid" is the Calendar from 1360 px: its heading and steps, then one sheet of four weeks, each
  // seven days and the week's column. "chat" is the Coach screen's thread: the athlete's bubbles at the
  // right, the coach's lines across the column.
  let { kind = "cards" } = $props();
</script>

<div class="skel" class:today={kind === "today" || kind === "week" || kind === "session"}
     class:cards={kind === "chart"} class:grid={kind === "grid"} class:chat={kind === "chat"} aria-hidden="true">
  {#if kind === "chat"}
    {#each [0, 1] as turn (turn)}
      <span class="ask" class:w45={turn === 0} class:w30={turn === 1}></span>
      <div class="said"><span class="bar"></span><span class="bar"></span><span class="bar w55"></span></div>
    {/each}
  {:else if kind === "grid"}
    <div class="row gbar"><span class="bar title w30"></span><span class="ctl step2"></span><span class="ctl step2"></span></div>
    <div class="gsheet">
      {#each [0, 1, 2, 3] as row (row)}
        <div class="grow">{#each Array(7) as _, day (day)}<span class="gday"><span class="bar gtile"></span></span>{/each}<span class="gweek"><span class="bar w55"></span><span class="bar fig w45"></span></span></div>
      {/each}
    </div>
  {:else if kind === "chart"}
    <!-- Stats: the bar with the steps and the index (and, on a wide screen, the size), then a card: its
         title, its number, the plot and the sentence. -->
    <div class="row sbar"><span class="bar w30"></span><span class="ctl step"></span><span class="ctl step"></span><span class="ctl seg"></span><span class="ctl wide"></span></div>
    <div class="scards">
      {#each [0, 1] as card (card)}
        <div class="card scard">
          <span class="bar w55"></span>
          <span class="bar fig w30"></span>
          <span class="plot"></span>
          <span class="bar take"></span>
        </div>
      {/each}
    </div>
  {:else if kind === "week"}
    <div class="wcol">
    <div class="whead"><span class="bar title w45"></span><span class="bar w30"></span></div>
    <div class="wsum">
      <div class="row wfigs"><span class="bar fig"></span><span class="bar fig"></span><span class="hphoto wphoto"></span></div>
      <div class="wstrip">{#each [40, 70, 55, 20, 85, 0, 30] as h, i (i)}<span class="wbar" style="height:{h}%"></span>{/each}</div>
    </div>
    <div class="wdays">
      {#each Array(7) as _, i (i)}<div class="wday"><span class="wdd"></span><span class="bar wline"></span></div>{/each}
    </div>
    </div>
  {:else if kind === "session"}
    <span class="bar back"></span>
    <div class="hero">
      <div class="htop page">
        <div class="htext">
          <span class="bar w45"></span>
          <span class="bar title"></span>
          <span class="bar chip"></span>
          <span class="bar fig"></span>
        </div>
        <span class="hphoto"></span>
      </div>
      <span class="bar figs"></span>
      <span class="bar prof full"></span>
    </div>
    <div class="card">
      <span class="bar w45"></span>
      {#each [0, 1, 2, 3] as row (row)}<span class="bar step"></span>{/each}
    </div>
  {:else if kind === "today"}
    <div class="hero">
      <div class="htop">
        <div class="htext">
          <span class="bar w45"></span>
          <span class="bar title"></span>
          <span class="bar fig"></span>
          <span class="bar fig w55"></span>
        </div>
        <span class="hphoto"></span>
      </div>
      <span class="bar prof"></span>
      <span class="bar btn"></span>
    </div>
    <span class="block md"></span>
    <span class="block md"></span>
  {:else}
    <span class="block lg"></span>
    <span class="block md"></span>
    <span class="block md"></span>
  {/if}
</div>

<style>
  .skel { display: flex; flex-direction: column; gap: var(--space-4); max-width: 1080px; margin: 0 auto; width: 100%; }
  .skel.today { max-width: 640px; }
  .row { display: flex; gap: var(--space-3); }
  .block, .bar, .hphoto { display: block; background: var(--surface-2); }
  /* Card-shaped: white on the page, as the cards that replace them. */
  .block { border-radius: var(--r-card); background: var(--surface); box-shadow: var(--shadow-card); }
  .md { height: 112px; }
  .lg { height: 190px; }
  /* A session card: text and figures beside the photo, then the profile (SessionHero's opened card, with
     its larger photo, for "session"; Today's old hero card, with its button, for "today"). */
  .hero { display: flex; flex-direction: column; gap: var(--space-4); padding-bottom: var(--space-5);
          border-radius: var(--r-hero); background: var(--surface); box-shadow: var(--shadow-card); overflow: hidden; }
  .htop { display: grid; grid-template-columns: minmax(0, 1fr) 42%; min-height: 196px; }
  .htext { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-5) var(--space-3) 0 var(--space-5); }
  .hphoto { border-bottom-left-radius: 60% 100%; }
  .bar { height: 14px; border-radius: var(--r-bar); width: 80%; }
  .w45 { width: 45%; }
  .w55 { width: 55%; }
  .title { height: 26px; width: 90%; }
  .fig { height: 34px; width: 70%; }
  .prof { height: 56px; width: auto; margin: 0 var(--space-5); }
  /* The Week screen: its heading, its figures, its seven days in one card. */
  .whead { display: flex; flex-direction: column; gap: var(--space-2); }
  .w30 { width: 30%; }
  .wdays { display: flex; flex-direction: column; padding: var(--space-2) var(--space-3); border-radius: var(--r-card);
           background: var(--surface); box-shadow: var(--shadow-card); }
  .wsum { display: flex; flex-direction: column; gap: var(--space-3); padding: 0 0 var(--space-3) var(--space-4);
          border-radius: var(--r-card); background: var(--surface); box-shadow: var(--shadow-card); overflow: hidden; }
  .wfigs { align-items: flex-start; }
  .wfigs .fig { width: 22%; margin-top: var(--space-3); }
  .wphoto { margin-left: auto; width: 31%; height: 66px; }
  .wstrip { display: flex; align-items: flex-end; gap: var(--space-3); height: 30px; padding-right: var(--space-4); }
  .wbar { flex: 1; background: var(--surface-2); border-radius: var(--r-bar) var(--r-bar) 0 0; }
  .wday { display: flex; align-items: center; gap: var(--space-4); height: 46px; }
  .wcol { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  /* The Coach screen's thread: a bubble at the right, then the coach's lines. */
  .skel.chat { max-width: none; gap: var(--space-5); padding-top: var(--space-6); }
  .ask { display: block; align-self: flex-end; height: 44px; border-radius: var(--r-card); background: var(--surface-2); }
  .said { display: flex; flex-direction: column; gap: var(--space-3); }
  .said .bar { width: 100%; }
  .said .bar.w55 { width: 55%; }
  /* The Calendar's grid, as CalendarGrid lays it out: the sheet's four rows of seven days and a column. */
  .skel.grid { max-width: none; gap: var(--space-3); }
  .gbar { align-items: center; }
  .gbar .bar { margin-right: auto; }
  .ctl.step2 { width: 112px; }
  .gsheet { display: flex; flex-direction: column; border-radius: var(--r-card); background: var(--surface);
            box-shadow: var(--shadow-card); overflow: hidden; }
  .grow { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)) 236px; min-height: 160px; }
  .grow + .grow { border-top: 1px solid var(--divider); }
  .gday, .gweek { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-3); }
  .gday + .gday, .gweek { border-left: 1px solid var(--divider); }
  .gtile { height: 64px; width: auto; border-radius: var(--r-input); }
  .wday + .wday { border-top: 1px solid var(--divider); }
  .wdd { width: 24px; height: 24px; border-radius: var(--r-input); background: var(--surface-2); flex: 0 0 auto; }
  .wline { width: 60%; }
  .btn { height: 56px; width: auto; margin: 0 var(--space-5); border-radius: var(--r-control); }
  /* The opened session: Back, the card with its half-width photo, then the structure's rows. */
  .back { height: 20px; width: 64px; }
  .htop.page { grid-template-columns: minmax(0, 1fr) 50%; min-height: clamp(232px, 62vw, 288px); }
  .chip { height: 22px; width: 84px; border-radius: var(--r-chip); }
  .figs { height: 48px; width: auto; margin: 0 var(--space-5); }
  .prof.full { height: 140px; }
  .card { display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-5); }
  .step { height: 36px; width: auto; }
  /* Stats: the bar above the cards, a card, as Stats and Reel lay them out. */
  .skel.cards { max-width: 1720px; }
  .sbar { align-items: center; }
  .sbar .bar { margin-right: auto; }
  .ctl { width: 44px; height: 44px; border-radius: var(--r-control); background: var(--surface); box-shadow: var(--shadow-card); }
  .ctl.wide { width: 92px; }
  .ctl.seg { width: 220px; height: 36px; background: var(--surface-2); box-shadow: none; }
  .scards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(440px, 100%), 1fr)); gap: var(--space-4); }
  .scard { gap: var(--space-3); padding: var(--space-4); min-height: 440px; }
  .plot { display: block; flex: 1; min-height: 240px; border-radius: var(--r-inner); background: var(--surface-2); }
  .take { height: 64px; width: auto; border-radius: var(--r-inner); }
  /* A phone: one card under the steps, at the height Stats gives it. */
  @media (max-width: 720px) {
    .scard { min-height: max(480px, calc(100svh - 208px - env(safe-area-inset-top) - env(safe-area-inset-bottom))); }
    .scard + .scard { display: none; }
    .ctl.seg { display: none; }
  }
  /* A wide screen has no steps, and the size control beside the index. */
  @media (min-width: 721px) { .ctl.step { display: none; } }
</style>
