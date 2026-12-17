<script>
  // Profile's Garmin card: whether the scheduled sync reads Garmin through a key, and the place to paste the athlete's
  // Garmin key (Garmin's personal key, made in Garmin Connect on the web, shown there once, valid a year at most).
  // The status is read when the card mounts and replaced by a save's answer, which carries the same body (garmin.js).
  // The key stays in its field only until Save is pressed: the field is emptied as the key is sent, and when the
  // form folds, so no answer, refusal or fold leaves it on the card, and no line on the card repeats it.
  // Below the key, once one is saved, the token relay (WORKLOG D290): the Google script that fetches Garmin's token
  // when Garmin refuses traen's server. Its steps hand over the script and take its web app's address, which the
  // card never shows again; a saved relay can be replaced or removed.
  import { onMount, tick } from "svelte";
  import Button from "./Button.svelte";
  import Fold from "./Fold.svelte";
  import LoadError from "./LoadError.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import ShoeWarning from "./ShoeWarning.svelte";
  import { localToday } from "../dates.js";
  import {
    expiryWarning, garminDay, loadGarmin, NEW_SCRIPT_URL, refusalLine, RELAY_SCRIPT, removeGarminRelay, routeLine,
    saveGarminKey, saveGarminRelay, yearFromToday,
  } from "../garmin.js";

  const uid = $props.id();
  const today = localToday();

  let status = $state(null); // GET /api/garmin, or a save's answer
  let loadError = $state(null); // the first read's failure, for LoadError
  let reading = $state(false);

  let key = $state(""); // the field's text, until Save is pressed
  let expires = $state(yearFromToday(today));
  let saving = $state(false);
  let formError = $state(null);
  let outcome = $state(null); // the last save's answer: "accepted" | "unchecked" | "saved"
  let pressed = $state(null); // the athlete's own press of Replace key; until then the fold follows the news
  let field = $state(null);

  async function load() {
    reading = true;
    try {
      status = await loadGarmin();
      loadError = null;
    } catch (e) {
      if (status === null) loadError = e; // a re-read after a save keeps the answer on screen
    } finally {
      reading = false;
    }
  }
  onMount(load);

  const saved = $derived(status?.key ?? null);
  const warning = $derived(expiryWarning(saved));
  // No key yet: the form is the card's one job, open. With one, it waits behind Replace key, and opens by itself
  // while the key is near its end; the athlete's own press wins from then on.
  const formOpen = $derived(!saved || (pressed ?? !!warning));

  const OUTCOME = {
    accepted: "Garmin accepted the key.",
    unchecked: "Key saved. Garmin could not be reached to check it; it is checked at the next sync.",
    saved: "Key saved.",
  };

  function toggle() {
    pressed = !formOpen;
    outcome = null;
    if (!pressed) {
      key = "";
      formError = null;
    }
  }

  // The relay: its own form, outcome and fold, as the key's.
  let relayUrl = $state("");
  let relaySaving = $state(false);
  let relayError = $state(null);
  let relayOutcome = $state(null); // "accepted" | "unchecked" | "saved" | "removed"
  let relayPressed = $state(null);
  let copied = $state(null); // "copied" | "failed", after Copy script
  let relayField = $state(null);

  const relay = $derived(status?.relay ?? null);
  const relayOpen = $derived(relayPressed ?? false);

  const RELAY_OUTCOME = {
    accepted: "Your script fetched a token from Garmin.",
    unchecked: "Script saved. Garmin gave it no token just now; it is asked again at the next sync.",
    saved: "Script saved.",
    removed: "Script removed. Garmin is asked directly.",
  };

  function toggleRelay() {
    relayPressed = !relayOpen;
    relayOutcome = null;
    copied = null;
    if (!relayPressed) {
      relayUrl = "";
      relayError = null;
    }
  }

  async function copyScript() {
    try {
      await navigator.clipboard.writeText(RELAY_SCRIPT);
      copied = "copied";
    } catch {
      copied = "failed";
    }
  }

  async function submitRelay(event) {
    event.preventDefault();
    if (relaySaving) return;
    const sent = relayUrl.trim();
    relayOutcome = null;
    if (!sent) {
      relayError = "Paste the web app URL first.";
      relayField?.focus();
      return;
    }
    relayError = null;
    relaySaving = true;
    try {
      const answer = await saveGarminRelay(sent);
      if (answer.route === undefined) {
        relayOutcome = "saved";
        await load();
      } else {
        status = answer;
        relayOutcome = answer.check === "accepted" || answer.check === "unchecked" ? answer.check : "saved";
      }
      relayUrl = "";
      relayPressed = false;
      copied = null;
    } catch (e) {
      relayError = refusalLine(e, sent);
      await tick();
      relayField?.focus();
    } finally {
      relaySaving = false;
    }
  }

  async function removeRelay() {
    if (relaySaving) return;
    relaySaving = true;
    relayError = null;
    try {
      const answer = await removeGarminRelay();
      if (answer.route === undefined) await load();
      else status = answer;
      relayOutcome = "removed";
      relayPressed = false;
    } catch (e) {
      relayError = refusalLine(e);
    } finally {
      relaySaving = false;
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (saving) return;
    const sent = key.trim();
    outcome = null;
    if (!sent) {
      formError = "Paste your Garmin key first.";
      field?.focus();
      return;
    }
    key = "";
    formError = null;
    saving = true;
    try {
      const answer = await saveGarminKey(sent, expires);
      if (answer.route === undefined) {
        outcome = "saved"; // taken, its answer cut off: the status read again
        await load();
      } else {
        status = answer;
        outcome = answer.check === "accepted" || answer.check === "unchecked" ? answer.check : "saved";
      }
      pressed = false;
      expires = yearFromToday(today);
      await tick();
      document.querySelector(`[aria-controls="${uid}-form"]`)?.focus();
    } catch (e) {
      formError = refusalLine(e, sent);
      await tick();
      field?.focus();
    } finally {
      saving = false;
    }
  }
</script>

<!-- The card carries its own title (DESIGN.md, principle 5); a status read that failed is its own card, which
     names what it could not load. -->
{#if loadError}
  <LoadError what="your Garmin settings" error={loadError} onretry={load} retrying={reading} />
{:else}
  <section class="card wrap" aria-labelledby="{uid}-cap">
    <SectionHeader title="Garmin" id="{uid}-cap" />
    {#if status === null}
      <p class="quiet">Loading…</p>
    {:else}
      <!-- The answer first, whether the sync reads through a key (DESIGN.md, principle 2), then the key's state. -->
      <p class="route">{routeLine(status.route)}</p>

      {#if saved}
        <div class="spec">
          <span class="sl">Key expires</span>
          <span class="sv tnum" class:none={!saved.expires_on}>{saved.expires_on ? garminDay(saved.expires_on, today) : "Not given"}</span>
        </div>
        {#if warning}<ShoeWarning {warning} />{/if}
      {/if}

      {#if outcome}<p class="ok" aria-live="polite">{OUTCOME[outcome]}</p>{/if}

      <div class="paste">
        {#if saved}
          <Fold open={formOpen} controls="{uid}-form" ontoggle={toggle}>Replace key</Fold>
        {/if}
        <form class="form" id="{uid}-form" hidden={!formOpen} onsubmit={submit} novalidate
              aria-label={saved ? "Replace your Garmin key" : "Add your Garmin key"}>
          <p class="how">
            <a href={status.create_key_url} target="_blank" rel="noopener noreferrer">Create a key in Garmin Connect<span class="sr">{" (opens in a new tab)"}</span></a>,
            choose one year, copy it and paste it here.
          </p>
          <label class="field">
            <span class="flabel">Garmin key</span>
            <input bind:this={field} type="password" bind:value={key} autocomplete="off" spellcheck="false" autocapitalize="off"
                   aria-invalid={formError ? "true" : undefined} aria-describedby={formError ? `${uid}-err` : undefined} />
          </label>
          <label class="field">
            <span class="flabel">Expires on</span>
            <input type="date" bind:value={expires} min={today} aria-describedby="{uid}-exp" />
            <span class="help" id="{uid}-exp">A year from today. Change it if you chose a shorter time.</span>
          </label>
          {#if formError}<p class="err" role="alert" id="{uid}-err">{formError}</p>{/if}
          <div class="acts">
            <Button type="submit" variant="primary" chevron={false} busy={saving}>{saving ? "Saving…" : "Save key"}</Button>
          </div>
        </form>
      </div>

      {#if saved}
        <!-- The token relay, under the key it serves: what fetches the token, then the way to set one up. -->
        <div class="paste relay">
          {#if relay}
            <div class="spec">
              <span class="sl">Token fetched by</span>
              <span class="sv">Your Google script</span>
            </div>
          {:else}
            <p class="how">If Garmin refuses to give traen's server its sign-in token, a small Google script in your account can fetch it instead.</p>
          {/if}
          {#if relayOutcome}<p class="ok" aria-live="polite">{RELAY_OUTCOME[relayOutcome]}</p>{/if}
          {#if relayError && !relayOpen}<p class="err" role="alert">{relayError}</p>{/if}
          <Fold open={relayOpen} controls="{uid}-relay" ontoggle={toggleRelay}>{relay ? "Replace or remove the script" : "Set up the Google script"}</Fold>
          <form class="form" id="{uid}-relay" hidden={!relayOpen} onsubmit={submitRelay} novalidate aria-label="Your Google script's address">
            <ol class="steps">
              <li><a href={NEW_SCRIPT_URL} target="_blank" rel="noopener noreferrer">Start a new Google Apps Script project<span class="sr">{" (opens in a new tab)"}</span></a>.</li>
              <li>
                Replace its code with traen's script.
                <span class="copy">
                  <Button type="button" variant="secondary" chevron={false} onclick={copyScript}>Copy script</Button>
                  {#if copied === "copied"}<span class="ok" aria-live="polite">Copied.</span>{/if}
                  {#if copied === "failed"}<span class="err" role="alert">Your browser didn't allow copying.</span>{/if}
                </span>
              </li>
              <li>Choose Deploy, then New deployment, then Web app. Set Execute as to Me and Who has access to Anyone (not Anyone with Google account), deploy, and allow access when Google asks.</li>
              <li>Copy the Web app URL and paste it here.</li>
            </ol>
            <label class="field">
              <span class="flabel">Web app URL</span>
              <input bind:this={relayField} type="url" bind:value={relayUrl} autocomplete="off" spellcheck="false" autocapitalize="off"
                     placeholder="https://script.google.com/macros/s/…/exec"
                     aria-invalid={relayError ? "true" : undefined} aria-describedby={relayError ? `${uid}-rerr` : undefined} />
            </label>
            {#if relayError}<p class="err" role="alert" id="{uid}-rerr">{relayError}</p>{/if}
            <div class="acts">
              <Button type="submit" variant="primary" chevron={false} busy={relaySaving}>{relaySaving ? "Checking…" : "Save script"}</Button>
              {#if relay}<Button type="button" variant="quiet" chevron={false} onclick={removeRelay}>Remove the script</Button>{/if}
            </div>
          </form>
        </div>
      {/if}
    {/if}
  </section>
{/if}

<style>
  /* As the Profile's other cards (ShoesCard, Notifications): the title, then the card's parts 16 px apart. */
  .wrap { display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-4) var(--space-5) var(--space-5); }
  .wrap > :global(.sh) { margin-bottom: calc(-1 * var(--space-1)); }
  .quiet { margin: 0; font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  /* The answer in ink at the body size, under the card's bolder title rather than a second heading beside it. */
  .route { margin: 0; font: 500 var(--fs-body)/1.4 var(--font-ui); color: var(--ink-0); }
  /* A spec row: the label and the day on one baseline (DESIGN.md, the system). */
  .spec { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3);
          padding-top: var(--space-3); border-top: 1px solid var(--divider); }
  .sl { font: 500 var(--fs-small)/1.35 var(--font-ui); color: var(--ink-2); }
  .sv { font: 600 var(--fs-body)/1.35 var(--font-ui); color: var(--ink-0); white-space: nowrap; }
  .sv.none { font-weight: 500; color: var(--ink-2); }
  .ok { margin: 0; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--done-ink); }
  .paste { display: flex; flex-direction: column; gap: var(--space-2); border-top: 1px solid var(--divider); padding-top: var(--space-3); }
  .form { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; max-width: 420px; }
  .form[hidden] { display: none; }
  .how { margin: 0; font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-1); }
  /* An inline link is an underlined word in ink (DESIGN.md, principle 4). */
  .how a { color: var(--ink-0); font-weight: 600; text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .how a:hover { text-decoration-thickness: 2px; }
  .how a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .flabel { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  /* The fields as the shoe form's (ShoesCard): 44 px, the control's edge, the body size (no zoom on a phone). */
  input { min-height: 44px; padding: 0 var(--space-3); border-radius: var(--r-control); border: 1.5px solid var(--border-control);
          background: var(--surface); color: var(--ink-0); font: 500 var(--fs-body) var(--font-ui); min-width: 0; width: 100%;
          box-sizing: border-box; }
  input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* Safari centres a date's value in its box; it reads from the left as the key above it does. */
  input[type="date"]::-webkit-date-and-time-value { text-align: left; }
  .help { font: 400 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-2); }
  .err { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  /* The relay's steps: a numbered list in the help text's voice, each link an underlined word in ink. */
  .steps { margin: 0; padding-left: var(--space-5); display: flex; flex-direction: column; gap: var(--space-2);
           font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-1); }
  .steps a { color: var(--ink-0); font-weight: 600; text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .steps a:hover { text-decoration-thickness: 2px; }
  .steps a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .copy { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
</style>
