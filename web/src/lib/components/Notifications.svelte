<script>
  import Fold from "./Fold.svelte";
  import LoadError from "./LoadError.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import { fmtDate, localToday } from "../dates.js";
  import { count } from "../words.js";
  import { deviceLabel, stateLine, supportLine } from "../push.js";
  import {
    currentSupport,
    disablePush,
    enablePush,
    forgetDevice,
    readNotificationSettings,
    sendTestPush,
    setNotificationPreferences,
    syncPushSubscription,
  } from "../notifications.js";

  const uid = $props.id();
  let aboutOpen = $state(false); // what a notification carries, folded under the phone's state
  let settings = $state(null); // GET /api/notifications
  let loadError = $state(null); // the settings read's failure (the Error, for LoadError), until one lands
  let reading = $state(false);
  let error = $state(null);
  let notice = $state(null);
  // What is waiting or saving, each true: "enable" | "disable" | "test" | a kind id | a device id.
  let busy = $state({});
  // One write at a time, in the order pressed: a press while another saves waits its turn instead
  // of being dropped, and no write's answer lands over a later one's.
  let queue = Promise.resolve();
  let thisDevice = $state(null); // this browser's server row, once synced
  let stale = $state(false); // subscribed under a key the server no longer uses
  let permission = $state(typeof Notification === "undefined" ? "default" : Notification.permission);

  const support = currentSupport();
  const readSettings = () => readNotificationSettings(() => settings);

  async function load() {
    error = null;
    reading = true;
    try {
      settings = await readSettings();
      loadError = null;
      const synced = await syncPushSubscription(settings);
      thisDevice = synced?.device ?? null;
      stale = !!synced?.stale;
      if (synced?.device) settings = await readSettings(); // last_seen_at moved
    } catch (e) {
      if (settings === null) loadError = e;
      else error = String(e?.message ?? e);
    } finally {
      reading = false;
    }
  }

  $effect(() => { load(); });

  const kinds = $derived(settings?.kinds ?? []);
  const devices = $derived(settings?.devices ?? []);
  const lastSent = $derived(settings?.recent?.[0] ?? null);
  const configured = $derived(!!settings?.configured);
  const canEnable = $derived(configured && !!support.model && permission !== "denied");
  const line = $derived(
    !configured
      ? "Not set up on this server yet."
      : !support.model
        ? supportLine(support)
        : stateLine({ permission, thisDevice, stale, deviceCount: devices.length }),
  );
  const on = $derived(configured && !!thisDevice);

  // The last word is cleared when a press is made, not when its turn comes: a write that waited
  // keeps the earlier one's error or notice on screen.
  function run(key, fn) {
    if (busy[key]) return queue; // this control's own press is already on its way
    busy = { ...busy, [key]: true };
    error = null;
    notice = null;
    queue = queue.then(async () => {
      try {
        await fn();
      } catch (e) {
        error = String(e?.message ?? e);
      } finally {
        const { [key]: _done, ...waiting } = busy;
        busy = waiting;
      }
    });
    return queue;
  }

  const enable = () =>
    run("enable", async () => {
      const out = await enablePush(settings.vapid_public_key, support);
      permission = out.permission;
      if (out.device) {
        thisDevice = out.device;
        stale = false;
        settings = await readSettings();
      }
    });

  const disable = () =>
    run("disable", async () => {
      await disablePush(thisDevice?.id, support);
      thisDevice = null;
      settings = await readSettings();
    });

  const test = () =>
    run("test", async () => {
      const out = await sendTestPush();
      notice = out.delivered > 0
        ? `Sent to ${count(out.delivered, "device")} — check the lock screen.`
        : `Nothing arrived: ${out.skipped ?? "every device refused it"}.`;
      settings = await readSettings();
    });

  const flip = (kind) =>
    run(kind.id, async () => {
      settings = await setNotificationPreferences({ [kind.id]: !kind.enabled });
    });

  const remove = (device) =>
    run(device.id, async () => {
      if (!devices.some((d) => d.id === device.id)) return; // gone while it waited (Turn off took it)
      if (device.id === thisDevice?.id) {
        await disablePush(device.id, support);
        thisDevice = null;
      } else {
        await forgetDevice(device.id);
      }
      settings = await readSettings();
    });

  // A device's stamps are instants: each is written on the viewer's own calendar day.
  const day = (iso) => (iso ? fmtDate(localToday(new Date(iso))) : "");
</script>

<!-- The card carries its own title, as every card's heading sits inside it (DESIGN.md, principle 5); a
     settings read that failed is its own card, which names what it could not load. -->
{#if loadError}
  <LoadError what="your notification settings" error={loadError} onretry={load} retrying={reading} />
{:else}
  <section class="card wrap" aria-label="Notifications">
    <SectionHeader title="Notifications" />

    <div class="body">
      {#if error}
        <p class="err serif">Couldn't update notifications: {error}</p>
      {/if}
      {#if notice}
        <p class="ok serif">{notice}</p>
      {/if}

      {#if settings === null}
        <p class="line serif">Loading…</p>
      {:else}
        <div class="row">
          <span class="dot" class:on aria-hidden="true"></span>
          <span class="line serif">{line}</span>
          {#if on}
            <!-- A pressed button stays focusable while it acts (aria-busy, not disabled), so a
                 keyboard keeps its place; a second press of it goes nowhere. -->
            <button class="act" aria-busy={busy.test ? "true" : undefined} onclick={test}
                    aria-label="Send a test notification to your devices">
              {busy.test ? "Sending…" : "Send a test"}
            </button>
            <button class="act" aria-busy={busy.disable ? "true" : undefined} onclick={disable}
                    aria-label="Turn notifications off on this device">
              {busy.disable ? "Turning off…" : "Turn off"}
            </button>
          {:else if canEnable}
            <button class="act primary" aria-busy={busy.enable ? "true" : undefined} onclick={enable}
                    aria-label="Enable notifications on this device">
              {busy.enable ? "Enabling…" : "Enable on this device"}
            </button>
          {/if}
        </div>

        <!-- The answer first, this phone's state; what a notification carries one tap under it, folded as the
             Profile's other long notes are (DESIGN.md, principles 2 and 6; the critic of round 26). -->
        <div class="aboutfold">
          <Fold open={aboutOpen} controls="{uid}-about" ontoggle={() => (aboutOpen = !aboutOpen)}>What a notification shows</Fold>
          <p class="about" id="{uid}-about" hidden={!aboutOpen}>
            Your phone can be told when a check-in is added or your training plan changes — with the
            app closed — and at 8 pm when one of today’s check-ins is still unanswered. A check-in’s
            notification shows its question; a session change’s shows the reason Claude gave for it, or
            what changed; a change to the plan itself says only “Plan updated”.
          </p>
        </div>

        {#if configured}
          <ul class="kinds" aria-label="Which notifications to receive">
            {#each kinds as kind (kind.id)}
              <li class="kind">
                <div class="ktext">
                  <span class="klabel" id={`kind-${kind.id}`}>{kind.label}</span>
                  <span class="khint">{kind.description}</span>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={kind.enabled}
                  aria-labelledby={`kind-${kind.id}`}
                  class="switch"
                  class:on={kind.enabled}
                  aria-busy={busy[kind.id] ? "true" : undefined}
                  onclick={() => flip(kind)}
                >
                  <span class="knob" aria-hidden="true"></span>
                </button>
              </li>
            {/each}
          </ul>

          {#if devices.length}
            <div class="devices">
              <span class="cap">Devices</span>
              <ul>
                {#each devices as device (device.id)}
                  <li class="device">
                    <div class="dtext">
                      <span class="dlabel">
                        {deviceLabel(device.user_agent)}
                        {#if device.id === thisDevice?.id}<span class="chip">This device</span>{/if}
                      </span>
                      <span class="dmeta tnum">
                        Seen {day(device.last_seen_at)}
                        {#if device.last_sent_at} · last notified {day(device.last_sent_at)}{/if}
                        {#if device.last_error} · <span class="derr">last push failed</span>{/if}
                      </span>
                    </div>
                    <button class="ghost" aria-busy={busy[device.id] ? "true" : undefined} onclick={() => remove(device)}
                            aria-label={`Remove ${deviceLabel(device.user_agent)}`}>
                      {busy[device.id] ? "Removing…" : "Remove"}
                    </button>
                  </li>
                {/each}
              </ul>
            </div>
          {/if}

          {#if lastSent}
            <p class="recent tnum">Last sent · {lastSent.title} · {day(lastSent.created_at)}
              {#if lastSent.failed}· <span class="derr">{lastSent.failed} failed</span>{/if}</p>
          {/if}
        {/if}
      {/if}
    </div>
  </section>
{/if}

<style>
  .wrap { display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-4) var(--space-5) var(--space-5); }
  .wrap > :global(.sh) { margin-bottom: calc(-1 * var(--space-1)); }
  .aboutfold { margin-top: var(--space-2); }
  .about { max-width: 58ch; margin: 0 0 var(--space-2); font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .about[hidden] { display: none; }
  .err { margin: 0 0 10px; color: var(--missed); }
  .ok { margin: 0 0 10px; color: var(--done-ink); }
  .row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--border-2); flex: 0 0 auto; }
  .dot.on { background: var(--done); }
  .line { flex: 1 1 200px; margin: 0; font-size: 13px; color: var(--ink-1); line-height: 1.45; }
  /* The app's buttons (Button.svelte): a pill outlined in the control edge, the one action to take (enabling)
     in the orange fill. Drawn here, not with Button, for the queue's pressing rules above. */
  .act { min-height: 44px; padding: 0 var(--space-4); background: var(--surface); border: 1.5px solid var(--border-control);
         border-radius: var(--r-control); font: 600 var(--fs-small) var(--font-ui); color: var(--ink-0); cursor: pointer; flex: 0 0 auto; }
  .act:hover { background: var(--surface-2); }
  /* The darker orange behind a 14 px label, for its contrast (the primary Button's label is 20 px). */
  .act.primary { background: var(--accent-text); border-color: var(--accent-text); color: var(--on-accent); }
  .act.primary:hover { color: var(--on-accent); background: var(--accent-text-press); border-color: var(--accent-text-press); }
  .act[aria-busy="true"], .ghost[aria-busy="true"], .switch[aria-busy="true"] { cursor: progress; }
  .act:focus-visible, .ghost:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }

  /* the switches */
  .kinds { list-style: none; margin: 12px 0 0; padding: 0; border-top: 1px solid var(--divider); }
  .kind { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--divider); }
  .kind:last-child { border-bottom: none; }
  .ktext { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .klabel { font: 600 14px var(--font-ui); color: var(--ink-1); }
  .khint { font: 12px/1.4 var(--font-ui); color: var(--ink-2); }
  /* A 44 x 44 target; the 26 px track is drawn inside it. A switch saving reads by its dashed
     edge and the progress cursor, never by fading. */
  .switch {
    flex: 0 0 auto; width: 44px; height: 44px; padding: 0; background: none; border: none; cursor: pointer;
    position: relative; touch-action: manipulation; -webkit-tap-highlight-color: transparent;
  }
  .switch::before {
    content: ""; position: absolute; left: 0; right: 0; top: 9px; height: 26px; box-sizing: border-box;
    border-radius: 999px; background: var(--border-2); border: 1px solid var(--border-control);
    transition: background 0.16s ease;
  }
  .switch.on::before { background: var(--accent); border-color: var(--accent); }
  .switch[aria-busy="true"]::before { border-style: dashed; }
  .switch .knob {
    position: absolute; top: 12px; left: 3px; width: 20px; height: 20px; border-radius: 50%;
    background: var(--surface); box-shadow: var(--shadow-knob); transition: transform 0.16s ease;
  }
  .switch.on .knob { transform: translateX(18px); }
  .switch:focus-visible { outline: none; }
  .switch:focus-visible::before { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (prefers-reduced-motion: reduce) { .switch::before, .switch .knob { transition: none; } }

  /* the devices */
  .devices { margin-top: 12px; display: flex; flex-direction: column; gap: 6px; }
  .devices ul { list-style: none; margin: 0; padding: 0; }
  .device { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid var(--divider); }
  .device:last-child { border-bottom: none; }
  .dtext { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .dlabel { font: 600 13px var(--font-ui); color: var(--ink-1); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  /* "This device" is a word in the line, never a chip (DESIGN.md: chips only to choose). */
  .chip { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .dmeta { font: 500 11px var(--font-ui); color: var(--ink-3); }
  .derr { color: var(--missed); }
  .ghost { min-height: 44px; min-width: 44px; background: none; border: none; padding: 0 var(--space-2); font: 600 12px var(--font-ui);
           color: var(--ink-2); cursor: pointer; flex: 0 0 auto; }
  .ghost:hover { color: var(--accent-text); }
  .recent { margin: 10px 0 0; font: 500 11px var(--font-ui); color: var(--ink-3); }
</style>
