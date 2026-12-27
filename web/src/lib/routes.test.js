import { describe, it, expect } from "vitest";
import { PAGES, parseAppHash, routeHash } from "./routes.js";

describe("parseAppHash — the coach routes", () => {
  // The in-app coach chat is back (the owner, 2026-12-19) as one thread on the Coach page. A bookmark,
  // an old push or a card's "talk it through" link from the first chat may still carry a thread or an
  // ask ref; each opens the Coach page, never a screen that no longer exists.
  it("opens the Coach page for every coach link, an old one with a thread or an ask ref too", () => {
    for (const hash of [
      "#/coach", "#/coach/thr_123", "#/coach?ask=decision%3Adec_ab12", "#/coach?ask=question:q_1f3e",
      "#/coach/interview", "#/coach/decision/dec_ab12",
    ]) {
      expect(parseAppHash(hash)).toEqual({ kind: "mode", mode: "coach" });
    }
  });

  it("puts Coach second in the navigation", () => {
    expect(PAGES.map((p) => p.id)).toEqual(["today", "coach", "calendar", "plan", "stats", "profile"]);
    expect(PAGES[1].label).toBe("Coach");
  });
});

describe("parseAppHash — the other routes", () => {
  it("parses activities, sessions, stats, profile and the nav modes", () => {
    expect(parseAppHash("#/activity/1955")).toEqual({ kind: "activity", key: "1955" });
    expect(parseAppHash("#/activities")).toEqual({ kind: "activities" });
    expect(parseAppHash("#/session/s_42")).toEqual({ kind: "session", id: "s_42" });
    expect(parseAppHash("#/stats")).toEqual({ kind: "stats", viewId: null });
    expect(parseAppHash("#/stats/load.pmc")).toEqual({ kind: "stats", viewId: "load.pmc" });
    expect(parseAppHash("#/reel")).toEqual({ kind: "stats", viewId: null }); // legacy URL
    expect(parseAppHash("#/profile")).toEqual({ kind: "profile", sub: "overview" });
    expect(parseAppHash("#/profile/zones")).toEqual({ kind: "profile", sub: "zones" });
    expect(parseAppHash("#/profile/suggest")).toEqual({ kind: "profile", sub: "suggest" });
    expect(parseAppHash("#/profile/settings")).toEqual({ kind: "profile", sub: "settings" });
    expect(parseAppHash("#/profile/memory")).toEqual({ kind: "profile", sub: "memory", at: null });
    expect(parseAppHash("#/profile/memory/rules")).toEqual({ kind: "profile", sub: "memory", at: "rules" });
    expect(parseAppHash("#/profile/memory/i_rule00000001")).toEqual({ kind: "profile", sub: "memory", at: "i_rule00000001" });
    expect(parseAppHash("#/strength")).toEqual({ kind: "strength", key: null });
    expect(parseAppHash("#/profile/nope")).toEqual({ kind: "profile", sub: "overview" });
    expect(parseAppHash("#/today")).toEqual({ kind: "mode", mode: "today" });
    expect(parseAppHash("#/calendar")).toEqual({ kind: "mode", mode: "calendar" });
  });

  it("parses the Week screen's week, and a bad one as this week (m003 TASK-012)", () => {
    expect(parseAppHash("#/calendar/2026-09-28")).toEqual({ kind: "calendar", week: "2026-09-28" });
    expect(parseAppHash("#/calendar/next")).toEqual({ kind: "mode", mode: "calendar" });
    expect(parseAppHash("#/calendar/2026-09-28?x=1")).toEqual({ kind: "calendar", week: "2026-09-28" });
  });

  // The Profile's coach log, wiki and owner's admin page, and the components page, went in the
  // final-design cleanup; a bookmark to one lands on a page that exists.
  it("lands a retired Profile page on the overview and the components page on Today", () => {
    for (const sub of ["logs", "wiki", "admin"]) {
      expect(parseAppHash(`#/profile/${sub}`)).toEqual({ kind: "profile", sub: "overview" });
    }
    expect(parseAppHash("#/design")).toEqual({ kind: "mode", mode: "today" });
    expect(parseAppHash("#/design?x=1")).toEqual({ kind: "mode", mode: "today" });
  });

  it("falls back to today for an empty or unknown hash", () => {
    expect(parseAppHash("")).toEqual({ kind: "mode", mode: "today" });
    expect(parseAppHash("#/")).toEqual({ kind: "mode", mode: "today" });
    expect(parseAppHash("#/nonsense")).toEqual({ kind: "mode", mode: "today" });
  });

  it("ignores a query rather than mis-parsing the path", () => {
    expect(parseAppHash("#/stats/load.pmc?x=1")).toEqual({ kind: "stats", viewId: "load.pmc" });
    expect(parseAppHash("#/session/s_42?x=1")).toEqual({ kind: "session", id: "s_42" });
    expect(parseAppHash("#/activity/1955?x=1")).toEqual({ kind: "activity", key: "1955" });
    expect(parseAppHash("#/today?x=1")).toEqual({ kind: "mode", mode: "today" });
  });
});

describe("routeHash — the hash each route is written as", () => {
  it.each([
    [{ kind: "activity", key: "1955" }, "#/activity/1955"],
    [{ kind: "activities" }, "#/activities"],
    [{ kind: "session", id: "s_42" }, "#/session/s_42"],
    [{ kind: "session", id: "s_42", log: true }, "#/session/s_42/log"],
    [{ kind: "stats", viewId: "load.weekly" }, "#/stats/load.weekly"],
    [{ kind: "profile", sub: "zones" }, "#/profile/zones"],
    [{ kind: "profile", sub: "memory", at: null }, "#/profile/memory"],
    [{ kind: "profile", sub: "memory", at: "i_rule00000001" }, "#/profile/memory/i_rule00000001"],
    [{ kind: "strength", key: null }, "#/strength"],
    [{ kind: "strength", key: "title:row, 1/2 grip" }, "#/strength/title%3Arow%2C%201%2F2%20grip"],
    [{ kind: "calendar", week: "2026-09-28" }, "#/calendar/2026-09-28"],
    [{ kind: "mode", mode: "plan" }, "#/plan"],
    [{ kind: "mode", mode: "coach" }, "#/coach"],
  ])("writes %o as %s, which reads back as the same route", (route, hash) => {
    expect(routeHash(route)).toBe(hash);
    expect(parseAppHash(hash)).toEqual(route);
  });

  it("writes a page's bare route for its default view", () => {
    expect(routeHash({ kind: "profile", sub: "overview" })).toBe("#/profile");
    expect(routeHash({ kind: "calendar", week: null })).toBe("#/calendar");
    expect(routeHash({ kind: "stats" })).toBe("#/stats");
  });

  it("every page the navigation reaches is a route of its own", () => {
    for (const page of PAGES) {
      const route = parseAppHash(routeHash({ kind: "mode", mode: page.id }));
      expect(route.kind === "mode" ? route.mode : route.kind).toBe(page.id);
    }
  });
});
