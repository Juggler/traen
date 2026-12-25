import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Tabs from "./Tabs.svelte";
import ProfileNav from "./ProfileNav.svelte";

// One tab bar wherever a screen has parts (the design audit of 2026-12-03 found the Profile's built
// apart from the activity's: halves of the width with a grey hover fill against words).
let apps = [];
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  for (const app of apps) await unmount(app);
  apps = [];
});
const show = (component, props) => {
  apps.push(mount(component, { target, props }));
  flushSync();
};

describe("the tab bar", () => {
  it("marks the shown part and hands a tap to its parent", () => {
    const onselect = vi.fn();
    show(Tabs, { tabs: [{ id: "a", label: "Overview" }, { id: "b", label: "Laps" }], active: "a", onselect,
                 label: "Activity sections" });
    const nav = target.querySelector("nav");
    expect(nav.getAttribute("aria-label")).toBe("Activity sections");
    const tabs = [...nav.querySelectorAll("button.tab")];
    expect(tabs.map((t) => t.getAttribute("aria-current"))).toEqual(["true", null]);
    tabs[1].click();
    expect(onselect).toHaveBeenCalledWith("b");
  });

  it("is the Profile's too, its sections each their own page", () => {
    show(ProfileNav, { active: "zones" });
    const nav = target.querySelector('nav[aria-label="Profile sections"]');
    expect(nav.classList.contains("tabs")).toBe(true);
    expect([...nav.querySelectorAll("button.tab")].map((t) => [t.textContent, t.getAttribute("aria-current")]))
      .toEqual([["Overview", null], ["Memory", null], ["Zones", "page"], ["Settings", null]]);
  });
});
