<script>
  // Where the athlete writes to the coach: a rounded box at the foot of the screen whose field grows with
  // the words, from one line to eight, then scrolls; and one round button at its end. The button sends
  // (an arrow), or, while the coach answers (`busy`), stops the answer (a square): the field stays open
  // to write the next message, and Enter waits for the answer to end. Send is never drawn disabled
  // (DESIGN.md, "Disabled buttons"): pressed with nothing written, it says so and puts the cursor in the
  // field. On a desktop Enter sends and Shift+Enter starts a new line; on a touch screen Enter is a new
  // line and the button sends. Enter inside an input method's composition (a Japanese or Chinese
  // keyboard picking its characters) never sends. Pressing the button keeps the focus in the field, so a
  // phone's keyboard stays up between messages. `value` is the draft, which the store keeps.
  import { MediaQuery } from "svelte/reactivity";
  import { watchKeyboard } from "../../keyboard.svelte.js";
  import { count } from "../../words.js";
  import { MAX_TEXT } from "../../coachStore.svelte.js";

  let { value = $bindable(""), busy = false, stopping = false, max = MAX_TEXT, onsend, onstop } = $props();

  const uid = $props.id();
  const touch = new MediaQuery("(hover: none) and (pointer: coarse)");
  // One line of 24 px and the field's 10 px above and below it; eight lines at most, then it scrolls.
  const MOST = 8 * 24 + 20;
  let field = $state(null);
  let asked = $state(false); // pressed Send with nothing written

  // The field's height follows its words, up to eight lines.
  $effect(() => {
    void value;
    if (!field) return;
    field.style.height = "auto";
    const full = field.scrollHeight;
    field.style.height = `${Math.min(full, MOST)}px`;
    field.style.overflowY = full > MOST ? "auto" : "hidden";
  });
  $effect(() => { if (value.trim()) asked = false; });
  $effect(() => (field && touch.current ? watchKeyboard(field) : undefined));
  // A desktop opens the screen ready to type; a phone waits for a tap, so its keyboard does not jump up.
  $effect(() => { if (field && !touch.current && window.matchMedia?.("(pointer: fine)")?.matches) field.focus({ preventScroll: true }); });

  const left = $derived(max - value.trim().length);
  const counter = $derived(left > 1000 ? null : left >= 0 ? `${count(left, "character")} left`
    : `${count(-left, "character")} too many`);

  function submit() {
    if (!value.trim()) {
      asked = true;
      field?.focus();
      return;
    }
    onsend?.();
  }
  function onkeydown(event) {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
    if (touch.current) return;
    event.preventDefault();
    if (!busy) submit();
  }
  function press() {
    if (busy) onstop?.();
    else submit();
  }
  // The button takes the press without taking the focus from the field (the phone's keyboard stays).
  function keepFocus(event) {
    if (document.activeElement === field) event.preventDefault();
  }
</script>

<div class="composer">
  <form class="box" onsubmit={(e) => { e.preventDefault(); press(); }}>
    <label class="sr" for="{uid}-field">Message</label>
    <textarea id="{uid}-field" bind:this={field} bind:value rows="1" placeholder="Message the coach"
              enterkeyhint={touch.current ? "enter" : "send"} autocomplete="off" {onkeydown}
              aria-describedby={asked || counter ? `${uid}-said` : undefined}></textarea>
    <button type="submit" class="act" class:stop={busy} aria-label={busy ? "Stop" : "Send"}
            aria-busy={stopping ? "true" : undefined} onpointerdown={keepFocus}>
      <span class="disc">
        <svg class="arrow" viewBox="0 0 20 20" aria-hidden="true"><path d="M10 15.5V4.5 M5.5 9l4.5-4.5L14.5 9" /></svg>
        <svg class="square" viewBox="0 0 20 20" aria-hidden="true"><rect x="6" y="6" width="8" height="8" rx="1.5" /></svg>
      </span>
    </button>
  </form>
  {#if asked || counter}
    <p class="said" id="{uid}-said" class:over={left < 0} aria-live="polite">{asked ? "Write a message first." : counter}</p>
  {/if}
</div>

<style>
  .composer { min-width: 0; }
  /* The box: the card's surface with a hairline edge, which takes the control's 3:1 edge while the field has
     focus: the field has it most of the time on this screen, so the accent there read as an alarm. */
  .box { display: flex; align-items: flex-end; gap: var(--space-1); margin: 0; padding: 6px 6px 6px var(--space-4);
         background: var(--surface); border: 1px solid var(--border-2); border-radius: var(--r-card);
         box-shadow: var(--shadow-card); cursor: text; transition: border-color var(--dur-1) var(--ease); }
  .box:focus-within { border-color: var(--border-control); }
  textarea { flex: 1; min-width: 0; height: 44px; max-height: calc(8 * 24px + 20px); margin: 0; padding: 10px 0;
             border: none; outline: none; resize: none; background: none; overflow-y: hidden;
             font: 400 var(--fs-body)/24px var(--font-ui); color: var(--ink-0); }
  textarea::placeholder { color: var(--ink-3); }
  /* The round button: a 44 px target around a 36 px disc in the accent, its glyph turning from the arrow to
     the square while the coach answers. */
  .act { flex: 0 0 auto; display: grid; place-items: center; width: 44px; height: 44px; padding: 0; border: none;
         border-radius: var(--r-control); background: none; cursor: pointer; touch-action: manipulation;
         -webkit-user-select: none; user-select: none; }
  .disc { position: relative; display: grid; place-items: center; width: 36px; height: 36px; border-radius: var(--r-control);
          background: var(--accent); color: var(--on-accent); transition: transform 140ms var(--ease-out); }
  .act:active .disc { transform: scale(0.97); }
  @media (hover: hover) and (pointer: fine) { .act:hover .disc { background: var(--accent-press); } }
  .act:focus-visible { outline: none; }
  .act:focus-visible .disc { outline: 2px solid var(--accent); outline-offset: 2px; }
  .disc svg { position: absolute; width: 20px; height: 20px; transition: opacity var(--dur-1) var(--ease-out),
                                                                     transform var(--dur-1) var(--ease-out); }
  .arrow { fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .square { fill: currentColor; opacity: 0; transform: scale(0.85); }
  .stop .arrow { opacity: 0; transform: scale(0.85); }
  .stop .square { opacity: 1; transform: none; }
  .act[aria-busy="true"] { cursor: progress; }
  .said { margin: var(--space-2) var(--space-4) 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2);
          font-variant-numeric: tabular-nums; }
  .said.over { color: var(--missed); }
</style>
