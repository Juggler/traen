"""Replay a synthetic athlete's months of plan items through traen's own store write and brief.

Investigation 2026-12-11-memory-handoff. Runs as a pytest module inside a detached worktree of traen
(copied to ``tests/traen/lab_mh/test_replay.py``), so it gets the suite's database fixtures on the
researcher's own test database. It never runs against production and writes only synthetic, made-up
text.

What it does: walks a synthetic history week by week on a moved clock. Each Monday it writes, through
``put_items`` (the store's one write, every check on), what a coach keeping the store as the contract
asks would write: next week's week item, a phase ahead of its start, goals, standing facts (durable ones
with no window, temporary ones with a window), hypotheses opened and closed on their check day,
illnesses and an injury as fact then episode, a weekly review, notes, asks and a few rules. Each
Wednesday from ``first_sample_week`` it builds the brief with ``build_brief`` under each arm and records,
per arm, the brief's size and cuts and, per category of open item, how many items have their id
printed (at least a line) and how many are only counted.

The dose and block parts are stubs of a fixed size (``dose_chars``): their own contents are not under
test, only the room they take, which the fixtures measured at about 3,900 (a moderate plan) to 6,500 (the
peak day) characters (``DOSE_MARK_CHARS``'s comment).

Arms (monkeypatched over ``traen.coach.items.brief``, nothing else changed):
- ``traen``: the brief as it is.
- ``ips``: the borrowed lifecycle rule (HL7 International Patient Summary: the current Problem List is
  kept apart from the History of Past Problems): at read, a week item whose ISO week ended before this
  week's Monday, and a set phase whose ``ends_on`` is before today, leave the index's lines and counts;
  one line says how many such items the store holds and where they are read.
- ``ips_durable``: ``ips`` plus the IPS's always-present durable sections: a standing fact with no
  window keeps its index line through the first cut, as a rule in force does (``_always_listed``).
- ``counts_only``: the naive floor: the index always cut to its counts.

Output: one JSON line per (seed, config, sample day, arm) to ``$MH_OUT`` (the private folder).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import random

import pytest
import time_machine
import yaml

from traen.analytics import plan_measures as pm
from traen.coach.items import brief as B
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.db.session import session_scope
from traen.plan.dates import iso_week_of, monday_of
from traen.schemas.plan_items import ItemPut

WORDS = ("made up words for a synthetic replay only nothing an athlete said and nothing a coach wrote "
         "the record keeps its shape and length ").split()

#: Configurations: the generator's rates per week and the stub's size. ``base`` is the exploration's;
#: the grid is the confirmation's (prereg.md).
CONFIGS = {
    "base": dict(durable_facts=0.5, window_facts=0.4, notes=0.25, hypotheses=0.5, rules=0.08,
                 asks=0.3, reviews=0.9, dose_chars=4_500),
}
GRID = {
    f"d{dose}_f{facts}": dict(durable_facts=facts, window_facts=0.4, notes=0.25, hypotheses=0.5, rules=0.08,
                              asks=0.3, reviews=0.9, dose_chars=dose)
    for dose in (3_900, 6_500) for facts in (0.25, 0.5, 1.0)
}

START = dt.date(2027, 1, 4)  # a Monday; the replay's first week (a made-up calendar)
ARMS = ("traen", "ips", "ips_durable", "recency", "ips_recency", "counts_only")


def words(rng: random.Random, n: int, tag: str) -> str:
    out = tag
    while len(out) < n:
        out += " " + rng.choice(WORDS)
    return out[:n].rstrip()


def clock(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=dt.UTC)


class Store:
    """The coach's side of the replay: each item's content and token, written through ``put_items``."""

    def __init__(self, engine) -> None:
        self.engine = engine
        self.items: dict[str, dict] = {}
        self.tokens: dict[str, str] = {}
        self.refusals: list[str] = []

    def put(self, day: dt.date, *contents: dict, ids: tuple[str | None, ...] | None = None) -> list[str]:
        ids = ids or tuple(None for _ in contents)
        puts = []
        for content, item_id in zip(contents, ids, strict=True):
            body = dict(content) if item_id is None else {"id": item_id, **content}
            puts.append(ItemPut(item_yaml=yaml.safe_dump(body, sort_keys=False),
                                base_revision="new" if item_id is None else self.tokens[item_id]))
        try:
            with time_machine.travel(clock(day), tick=False):
                result = put_items(self.engine, puts, reason="synthetic replay", author="mcp",
                                   stamp_measures=pm.stamp, print_measure=pm.print_measure)
        except PlanItemsRefused as exc:
            self.refusals.append(f"{exc.code}: {contents[0]['kind']}: {exc.message[:200]}")
            return []
        out = []
        for outcome, content in zip(result.items, contents, strict=True):
            self.items[outcome.id] = dict(content)
            self.tokens[outcome.id] = outcome.base_revision
            out.append(outcome.id)
        return out

    def update(self, day: dt.date, item_id: str, **changes) -> None:
        content = {**self.items[item_id], **changes}
        self.put(day, content, ids=(item_id,))


def phase_plan(weeks: int, rng: random.Random) -> list[tuple[int, int]]:
    """Consecutive phases of 4 to 10 whole weeks over the replay (week indexes, inclusive)."""
    out, w = [], 0
    while w < weeks + 12:
        n = rng.randint(4, 10)
        out.append((w, w + n - 1))
        w += n
    return out


def replay(engine, seed: int, cfg: dict, weeks: int, first_sample_week: int, sink) -> dict:
    rng = random.Random(seed)
    store = Store(engine)
    phases = phase_plan(weeks, rng)
    written_phases: set[int] = set()
    goal_weeks = sorted(rng.sample(range(6, weeks + 8), 3))
    goals: dict[str, dt.date] = {}
    open_hyp: dict[str, dt.date] = {}
    open_eps: dict[str, dt.date] = {}
    open_asks: dict[str, dt.date] = {}
    open_notes: list[str] = []
    rules: list[str] = []
    illness_weeks = set(rng.sample(range(2, weeks), 3))
    injury_week = rng.randrange(4, weeks)
    roles = ("step", "step", "hold", "unload")
    summary = {"seed": seed, "writes": 0}

    for w in range(weeks):
        monday = START + dt.timedelta(weeks=w)
        if w == 0:  # the first week's item, written on the day the store starts
            store.put(monday, {"kind": "week", "status": "set", "week": iso_week_of(monday), "role": "hold",
                               "intent": words(rng, rng.randint(80, 400), "intent")})
        # Next week's item.
        nxt = monday + dt.timedelta(weeks=1)
        latest_week = store.put(monday, {"kind": "week", "status": "set", "week": iso_week_of(nxt),
                                         "role": roles[w % 4], "intent": words(rng, rng.randint(80, 400), "intent")})
        # A phase, written in the week before it starts (the first on day one).
        for n, (a, b) in enumerate(phases):
            if n not in written_phases and (a == w + 1 or (a == 0 and w == 0)):
                start = START + dt.timedelta(weeks=a)
                end = START + dt.timedelta(weeks=b, days=6)
                store.put(monday, {"kind": "phase", "status": "set", "title": f"phase {n}",
                                   "starts_on": start.isoformat(), "ends_on": end.isoformat(),
                                   "purpose": words(rng, rng.randint(80, 300), "purpose"),
                                   "rhythm": words(rng, 40, "rhythm"),
                                   "method": {"all": words(rng, rng.randint(300, 1_500), "method")}})
                written_phases.add(n)
        # Goals, set early; closed done the Monday after their day.
        if w == 0:
            for k, gw in enumerate(goal_weeks):
                on = START + dt.timedelta(weeks=gw, days=6)
                ids = store.put(monday, {"kind": "goal", "status": "planned", "title": f"goal {k}",
                                         "on": on.isoformat(), "priority": "ABC"[k % 3],
                                         "target": words(rng, 120, "target"), "role": words(rng, 80, "role")})
                if ids:
                    goals[ids[0]] = on
        for gid, on in list(goals.items()):
            if on < monday:
                store.update(monday, gid, status="done")
                del goals[gid]
                ahead = monday + dt.timedelta(weeks=rng.randint(10, 20), days=6)
                ids = store.put(monday, {"kind": "goal", "status": "planned", "title": words(rng, 30, "goal"),
                                         "on": ahead.isoformat(), "priority": rng.choice("ABC"),
                                         "target": words(rng, 120, "target"), "role": words(rng, 80, "role")})
                if ids:
                    goals[ids[0]] = ahead
        # Durable standing facts (no window) and temporary ones (a window of one to three weeks).
        for _ in range(sum(rng.random() < cfg["durable_facts"] / 2 for _ in range(2))):
            store.put(monday, {"kind": "fact", "status": "standing", "said_on": monday.isoformat(),
                               "said_by": "athlete", "relayed": False,
                               "quote": words(rng, rng.randint(40, 250), "durable")})
        if rng.random() < cfg["window_facts"]:
            start = monday + dt.timedelta(days=rng.randint(0, 20))
            end = start + dt.timedelta(days=rng.randint(2, 20))
            store.put(monday, {"kind": "fact", "status": "standing", "said_on": monday.isoformat(),
                               "said_by": "athlete", "relayed": False,
                               "quote": words(rng, rng.randint(40, 200), "window"),
                               "window": {"starts_on": start.isoformat(), "ends_on": end.isoformat(),
                                          "sports_closed": []}})
        # Notes: open, some closed four to twelve weeks later.
        if rng.random() < cfg["notes"]:
            ids = store.put(monday, {"kind": "note", "status": "open", "title": words(rng, 40, "note"),
                                     "text": words(rng, rng.randint(80, 600), "text")})
            open_notes += ids
        for nid in list(open_notes):
            if rng.random() < 0.08:
                store.update(monday, nid, status="closed")
                open_notes.remove(nid)
        # Hypotheses: opened with a check day two to five weeks on; closed on the Monday after it.
        if rng.random() < cfg["hypotheses"]:
            check = monday + dt.timedelta(days=rng.randint(14, 35))
            ids = store.put(monday, {"kind": "hypothesis", "status": "open",
                                     "claim": words(rng, rng.randint(60, 250), "claim"),
                                     "check_on": check.isoformat(), "evidence": words(rng, 150, "evidence"),
                                     "would_change": words(rng, 120, "would change")})
            if ids:
                open_hyp[ids[0]] = check
        for hid, check in list(open_hyp.items()):
            if check < monday:
                store.update(monday, hid, status=rng.choice(("supported", "refuted", "inconclusive")),
                             outcome=words(rng, 150, "outcome"))
                del open_hyp[hid]
        # Rules: a few, some lifted.
        if rng.random() < cfg["rules"] or w == 0:
            ids = store.put(monday, {"kind": "rule", "status": "in_force", "title": words(rng, 40, "rule"),
                                     "rule_class": "plan", "set_by": "athlete", "sports": ["run"],
                                     "review_on": "standing", "limit": words(rng, 100, "limit"),
                                     "reason": words(rng, 80, "reason"), "lifts_when": words(rng, 60, "lifts")})
            rules += ids
        for rid in list(rules):
            if rng.random() < 0.03:
                store.update(monday, rid, status="lifted")
                rules.remove(rid)
        # Illness and injury: the report as a fact, then the episode; resolved one to three weeks on.
        if w in illness_weeks or w == injury_week:
            kind = "injury" if w == injury_week else "illness"
            fid = store.put(monday, {"kind": "fact", "status": "standing", "said_on": monday.isoformat(),
                                     "said_by": "athlete", "relayed": False,
                                     "quote": words(rng, 120, kind)})
            if fid:
                eids = store.put(monday, {"kind": "episode", "status": "active", "episode_type": kind,
                                          "site": "not stated" if kind == "illness" else "calf",
                                          "onset": monday.isoformat(),
                                          "next_check_on": (monday + dt.timedelta(days=7)).isoformat(),
                                          "rests_on": fid[0], "current_state": words(rng, 100, "state")})
                if eids:
                    open_eps[eids[0]] = monday + dt.timedelta(weeks=rng.randint(1, 3))
        for eid, end in list(open_eps.items()):
            if end <= monday:
                store.update(monday, eid, status="resolved",
                             closed_on=(monday - dt.timedelta(days=1)).isoformat())
                del open_eps[eid]
        # Asks: answered one to two weeks on.
        if rng.random() < cfg["asks"]:
            ids = store.put(monday, {"kind": "ask", "status": "open", "question": words(rng, 100, "question"),
                                     "waits_on": "athlete"})
            if ids:
                open_asks[ids[0]] = monday + dt.timedelta(weeks=rng.randint(1, 2))
        for aid, due in list(open_asks.items()):
            if due <= monday:
                store.update(monday, aid, status="answered", answer=words(rng, 80, "answer"))
                del open_asks[aid]
        # The review of last week.
        if w > 0 and rng.random() < cfg["reviews"]:
            last = monday - dt.timedelta(weeks=1)
            store.put(monday, {"kind": "review", "status": "written", "about": iso_week_of(last),
                               "on": monday.isoformat(), "what_happened": words(rng, rng.randint(100, 800), "w"),
                               "lessons": [{"text": words(rng, 120, "lesson"), "changed": latest_week[0]}]
                               if latest_week and rng.random() < 0.4 else []})

        if w >= first_sample_week and (w - first_sample_week) % int(os.environ.get("MH_EVERY", "1")) == 0:
            wednesday = monday + dt.timedelta(days=2)
            for arm in ARMS:
                sink.write(json.dumps(measure(engine, store, wednesday, cfg, arm) | {"seed": seed, "week": w})
                           + "\n")
    summary["refusals"] = store.refusals
    summary["items"] = len(store.items)
    kinds: dict[str, dict[str, int]] = {}
    for content in store.items.values():
        per = kinds.setdefault(content["kind"], {})
        per[content["status"]] = per.get(content["status"], 0) + 1
    summary["kinds"] = kinds
    return summary


# ── the arms ─────────────────────────────────────────────────────────────────

_ORIG_INDEX_OPEN = B._index_open
_ORIG_ALWAYS = B._always_listed
_ORIG_INDEX = B.index
_ORIG_COUNTS = B._index_counts


def _expired(ctx, entry) -> bool:
    if entry.kind == "week":
        return _week_monday(entry.item.week) < monday_of(ctx.today)
    if entry.kind == "phase":
        return entry.item.ends_on < ctx.today
    if entry.kind == "fact" and entry.item.window is not None and entry.item.window.ends_on is not None:
        return entry.item.window.ends_on < monday_of(ctx.today)
    return False


def _week_monday(iso_week: str) -> dt.date:
    year, week = iso_week.split("-W")
    return dt.date.fromisocalendar(int(year), int(week), 1)


def _history_line(ctx) -> list[str]:
    n = sum(1 for e in ctx.items.values() if e.is_open and e.id not in ctx.shown and _expired(ctx, e))
    return [f"history: {n} past weeks, ended phases and fact windows (plan_items, plan_history)"] if n else []


def _arm(monkeypatch_ctx, arm: str):
    if arm in ("ips", "ips_durable", "ips_recency"):
        def index_open(ctx):
            return [e for e in _ORIG_INDEX_OPEN(ctx) if not _expired(ctx, e)]

        def index(ctx):
            return _ORIG_INDEX(ctx) + _history_line(ctx)

        def counts(ctx):
            return _ORIG_COUNTS(ctx) + _history_line(ctx)

        monkeypatch_ctx.setattr(B, "_index_open", index_open)
        monkeypatch_ctx.setattr(B, "index", index)
        monkeypatch_ctx.setattr(B, "_index_counts", counts)
    if arm == "ips_durable":
        def always(ctx, entry):
            return _ORIG_ALWAYS(ctx, entry) or (entry.kind == "fact" and entry.item.window is None)

        monkeypatch_ctx.setattr(B, "_always_listed", always)
    if arm == "counts_only":
        monkeypatch_ctx.setattr(B, "index", _ORIG_COUNTS)
    if arm in ("recency", "ips_recency"):
        history = arm == "ips_recency"

        def counts(ctx):
            # The naive recency rule: when the index is cut, its first lines are kept (always-listed
            # ones), then the most recently created open items' lines, as many as ``_RECENT_K``; the
            # rest counted. ``measure`` picks the largest K that adds no cut and stays in the budget.
            rest = B._index_open(ctx)  # the IPS rule's, when the arm has it
            keep = {e.id for e in sorted((e for e in rest if not _ORIG_ALWAYS(ctx, e)),
                                         key=lambda e: (e.created_at, e.id), reverse=True)[:_RECENT_K[0]]}
            lines = [B._index_line(e) for e in rest if e.id in keep and not _ORIG_ALWAYS(ctx, e)]
            original = _ORIG_COUNTS(ctx)
            out = original[:-1] + lines + original[-1:] if original else lines
            return out + (_history_line(ctx) if history else [])

        monkeypatch_ctx.setattr(B, "_index_counts", counts)


CATEGORIES = ("durable_fact", "window_fact_now", "window_fact_later", "window_fact_ended", "note", "week_past", "week_ahead",
              "phase_ended", "phase_ahead", "hypothesis", "goal", "rule", "episode")


def category(ctx_today: dt.date, kind: str, content: dict) -> str | None:
    if kind == "fact":
        window = content.get("window")
        if window is None:
            return "durable_fact"
        first = monday_of(ctx_today)
        start, end = dt.date.fromisoformat(window["starts_on"]), dt.date.fromisoformat(window["ends_on"])
        if end < first:
            return "window_fact_ended"
        return "window_fact_now" if start <= first + dt.timedelta(days=13) else "window_fact_later"
    if kind == "week":
        monday = _week_monday(content["week"])
        if monday < monday_of(ctx_today):
            return "week_past"
        return "week_ahead" if monday > monday_of(ctx_today) + dt.timedelta(days=7) else None
    if kind == "phase":
        if dt.date.fromisoformat(content["ends_on"]) < ctx_today:
            return "phase_ended"
        return "phase_ahead" if dt.date.fromisoformat(content["starts_on"]) > ctx_today else None
    return kind if kind in ("note", "hypothesis", "goal", "rule", "episode") else None


OPEN = {"fact": "standing", "note": "open", "week": "set", "phase": "set", "hypothesis": "open",
        "goal": "planned", "rule": "in_force", "episode": ("active", "monitoring")}


def stub(n: int):
    line = "x" * 150

    def reader(session, *, today):
        return [line] * (n // 151) + ["x" * (n % 151)]
    return reader


_RECENT_K = [0]


def _build(engine, day: dt.date, cfg: dict, arm: str):
    with pytest.MonkeyPatch.context() as mp:
        _arm(mp, arm)
        with time_machine.travel(clock(day), tick=False), session_scope(engine) as s:
            return B.build_brief(s, today=day, measure_reader=pm.print_measure,
                                 dose_reader=stub(cfg["dose_chars"]), block_reader=stub(1_300))


def measure(engine, store: Store, day: dt.date, cfg: dict, arm: str) -> dict:
    _RECENT_K[0] = 0
    brief = _build(engine, day, cfg, arm)
    if arm in ("recency", "ips_recency") and brief.cut == ["index to its counts"]:
        lo, hi = 0, len(store.items)
        while lo < hi:  # the largest K whose brief keeps the same single cut
            mid = (lo + hi + 1) // 2
            _RECENT_K[0] = mid
            trial = _build(engine, day, cfg, arm)
            if trial.cut == ["index to its counts"] and not trial.over_budget:
                lo = mid
            else:
                hi = mid - 1
        _RECENT_K[0] = lo
        brief = _build(engine, day, cfg, arm)
    shown: dict[str, list[int]] = {c: [0, 0] for c in CATEGORIES}
    for item_id, content in store.items.items():
        kind, status = content["kind"], content["status"]
        open_ = status in OPEN.get(kind, ()) if isinstance(OPEN.get(kind), tuple) else status == OPEN.get(kind)
        if not open_:
            continue
        cat = category(day, kind, content)
        if cat is None:
            continue
        shown[cat][0] += 1
        shown[cat][1] += item_id in brief.text
    return {"arm": arm, "day_index": (day - START).days, "chars": brief.chars, "cuts": brief.cut,
            "over": brief.over_budget, "shown": shown, "dose_chars": cfg["dose_chars"]}


# ── the runs ─────────────────────────────────────────────────────────────────


def _run(engine, config_names, seeds, weeks, first_sample_week):
    out_path = os.environ["MH_OUT"]
    with open(out_path, "a") as sink:
        for name in config_names:
            cfg = (CONFIGS | GRID)[name]
            for seed in seeds:
                # Every replay on an empty store: the suite resets the database per test, so the
                # parametrised test below runs one replay per call.
                summary = replay(engine, seed, cfg, weeks, first_sample_week, _Tagged(sink, name))
                sink.write(json.dumps({"summary": summary, "config": name}) + "\n")


class _Tagged:
    def __init__(self, sink, name):
        self.sink, self.name = sink, name

    def write(self, line):
        if line.strip():
            row = json.loads(line)
            row["config"] = self.name
            self.sink.write(json.dumps(row) + "\n")


def _plan():
    configs = os.environ.get("MH_CONFIGS", "base").split(",")
    seeds = [int(s) for s in os.environ.get("MH_SEEDS", "1").split(",")]
    return [(c, s) for c in configs for s in seeds]


@pytest.mark.parametrize(("config_name", "seed"), _plan())
def test_replay(engine, config_name, seed):
    weeks = int(os.environ.get("MH_WEEKS", "52"))
    _run(engine, [config_name], [seed], weeks, int(os.environ.get("MH_FIRST", "4")))
