<script>
  // The Profile's sections on the one tab bar (Tabs), held under the top bar on a phone.
  import Tabs from "./Tabs.svelte";
  let { active = "overview", onselect } = $props();
  const sections = [
    { id: "overview", label: "Overview" },
    { id: "memory", label: "Memory" },
    { id: "zones", label: "Zones" },
    { id: "settings", label: "Settings" },
  ];
</script>

<div class="profile-nav">
  <Tabs tabs={sections} {active} {onselect} label="Profile sections" current="page" />
</div>

<style>
  .profile-nav { width: 100%; max-width: 1040px; margin: 0 auto var(--space-4); }
  @media (max-width: 720px) {
    .profile-nav { position: sticky; top: env(safe-area-inset-top, 0px); z-index: 10; margin: -16px -16px 16px; width: calc(100% + 32px);
                   padding: 0 16px; background: var(--app-bg); }
  }
</style>
