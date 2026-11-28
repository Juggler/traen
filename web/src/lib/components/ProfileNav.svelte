<script>
  let { active = "overview", onselect } = $props();
  const sections = [
    { id: "overview", label: "Overview" },
    { id: "zones", label: "Zones" },
  ];
</script>

<nav class="profile-nav" aria-label="Profile sections">
  {#each sections as section (section.id)}
    <button
      type="button"
      class:active={active === section.id}
      aria-current={active === section.id ? "page" : undefined}
      onclick={() => onselect?.(section.id)}
    >
      {section.label}
    </button>
  {/each}
</nav>

<style>
  .profile-nav { width: 100%; max-width: 1040px; margin: 0 auto 16px; display: flex; gap: 4px;
                 border-bottom: 1px solid var(--border-1); }
  button { min-height: 44px; padding: 0 14px; background: none; border: none; border-bottom: 2px solid transparent;
           color: var(--ink-2); font: 600 13px var(--font-ui); cursor: pointer; }
  button:hover { color: var(--ink-0); background: var(--surface-2); }
  button.active { color: var(--ink-0); border-bottom-color: var(--accent); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: 6px; }
  @media (max-width: 720px) {
    .profile-nav { position: sticky; top: env(safe-area-inset-top, 0px); z-index: 10; margin: -16px -16px 16px; width: calc(100% + 32px);
                   padding: 0 10px; background: var(--app-bg); }
    button { flex: 1; padding: 0 8px; }
  }
</style>
