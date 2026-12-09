"""The import rehearsal (package 4, HOW; the definition of done's "the import works at real size").

A move of invented items at the size of paper test 1 (its counts and lengths per kind, nothing
else): every kind, the import prompt's order, batches of at most 50 through the handler ``/mcp``
runs, a redo after a dropped answer, the undo of a batch and its redo, and an undone batch corrected
and written again (a past week by the update of its withdrawn item, any other kind as new items). It
runs at the 38 rules in force paper test 1 counted and at the 21 a pruned import brings. Then what
the athlete and their Claude get: the brief's never-cut part within its mark, a sub-sport limit, "not stated"
sports and a paired gate's rule unchanged and uncut in it, and the Plan page with its time. Run
with ``-s`` to see the measured sizes and time. Invented text only.
"""

from __future__ import annotations

import datetime as dt
import sys
import time

import pytest
import time_machine
import yaml
from sqlalchemy import func, select

from tests.traen.mcp_calls import mcp_call, mcp_result
from traen.analytics.plan_measures import print_measure
from traen.coach.block import brief_block
from traen.coach.dose import brief_dose
from traen.coach.items.brief import FIXED_MARK_CHARS, build_brief
from traen.db.context import use_athlete
from traen.db.plan_item_models import PlanItem
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.pages.dashboard.plan_page import build_plan_page
from traen.schemas import plan_items as pi
from traen.schemas.plan_items import ITEMS_MAX, NOT_STATED

SUBJECT = "test|plan-import-rehearsal"
#: Wednesday 2026-11-25 (2026-W48), midday UTC.
CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)
TODAY = CLOCK.date()
THIS_MONDAY = dt.date(2026, 11, 23)

#: Paper test 1's items per kind (its second pass for the asks; computed blocks and sessions are not
#: imported), 274 in all.
COUNTS = {"fact": 22, "episode": 2, "goal": 18, "phase": 38, "rule": 78, "gate": 29, "week": 11,
          "hypothesis": 14, "ask": 9, "review": 7, "note": 46}
#: Their characters of text per kind.
CHARS = {"fact": 3_936, "episode": 1_049, "goal": 1_927, "phase": 10_053, "rule": 14_081, "gate": 6_235,
         "week": 849, "hypothesis": 2_287, "ask": 1_243, "review": 1_428, "note": 5_785}
#: Of the 78 rules: 38 in force holding 7,646 characters (13 restrictions), the rest closed history.
RULES_IN_FORCE, RESTRICTIONS, RULES_IN_FORCE_CHARS = 38, 13, 7_646
#: After the pruning (21): the same length per rule and the same share of restrictions.
PRUNED_RULES_IN_FORCE = 21

SUB_SPORT = "No open-water swims before the marina reopens; swims in the pool are not covered by this."
UNSTATED_SPORTS = "Nothing is booked on the last evening before a travel day, whatever was planned for it."
PAIRED = "The second weekly club ride waits until the gate about this rule is decided."

_WORDS = "invented words that fill a rehearsal item and say nothing about anyone at all "


def _text(chars: int, tag: str) -> str:
    """Invented text of about ``chars`` characters that begins with its own tag, so none repeats."""
    body = f"{tag} {_WORDS * (chars // len(_WORDS) + 1)}"[:max(chars, len(tag) + 2)].rstrip()
    return body if body != tag else f"{tag} x"


def _share(kind: str, texts: int = 1) -> int:
    return CHARS[kind] // COUNTS[kind] // texts


def _facts() -> list[dict]:
    return [{
        "kind": "fact", "status": "standing", "said_by": "athlete",
        # Two thirds carry no day: the notes' declared history.
        "said_on": NOT_STATED if n % 3 else (TODAY - dt.timedelta(days=n + 1)).isoformat(),
        "quote": _text(_share("fact"), f"fact {n}"),
    } for n in range(COUNTS["fact"])]


def _episodes(facts: list[str]) -> list[dict]:
    return [{
        "kind": "episode", "status": "active", "episode_type": "illness", "site": NOT_STATED, "onset": NOT_STATED,
        "next_check_on": NOT_STATED, "rests_on": facts[n], "current_state": _text(_share("episode"), f"state {n}"),
    } for n in range(COUNTS["episode"])]


def _goals() -> list[dict]:
    out = []
    for n in range(COUNTS["goal"]):
        past = n >= 6  # twelve of eighteen are over
        out.append({
            "kind": "goal", "title": f"Goal {n}", "priority": "ABC"[n % 3],
            "status": ("done", "did_not_finish", "did_not_start")[n % 3] if past else "planned",
            "on": (TODAY + dt.timedelta(days=(-30 * n) if past else 30 * (n + 1))).isoformat(),
            "target": _text(_share("goal", 2), f"target {n}"), "role": _text(_share("goal", 2), f"role {n}"),
            "measures": [{"measure": "threshold", "anchor": "ftp"}],
            **({"after_the_fact": True} if past else {}),
        })
    return out


def _phases() -> list[dict]:
    spans = [(THIS_MONDAY - dt.timedelta(days=14 * k), THIS_MONDAY - dt.timedelta(days=14 * k - 13))
             for k in range(20, 0, -1)]
    spans.append((THIS_MONDAY, THIS_MONDAY + dt.timedelta(days=27)))
    after = THIS_MONDAY + dt.timedelta(days=28)
    spans += [(after + dt.timedelta(days=14 * k), after + dt.timedelta(days=14 * k + 13)) for k in range(17)]
    size = _share("phase", 3)
    return [{
        "kind": "phase", "status": "set", "title": f"Phase {n}", "starts_on": start.isoformat(),
        "ends_on": end.isoformat(), "purpose": _text(size, f"purpose {n}"), "rhythm": _text(size, f"rhythm {n}"),
        "method": {"all": _text(size, f"method {n}")},
        **({"after_the_fact": True} if end < TODAY else {}),
    } for n, (start, end) in enumerate(spans)]


def _rules(rules_in_force: int) -> list[dict]:
    in_force_text = RULES_IN_FORCE_CHARS // RULES_IN_FORCE
    closed_text = (CHARS["rule"] - in_force_text * rules_in_force) // (COUNTS["rule"] - rules_in_force)
    restrictions = round(RESTRICTIONS * rules_in_force / RULES_IN_FORCE)
    named = {0: ("No open water", ["swim"], SUB_SPORT), 1: ("Travel eve", NOT_STATED, UNSTATED_SPORTS),
             2: ("Second club ride", ["bike"], PAIRED)}
    out = []
    for n in range(COUNTS["rule"]):
        in_force = n < rules_in_force
        restriction = n < restrictions
        size = (in_force_text if in_force else closed_text) // (5 if restriction else 3)
        title, sports, limit = named.get(n, (f"Rule {n}", ["run"], _text(size, f"limit {n}")))
        out.append({
            "kind": "rule", "status": "in_force" if in_force else "lifted", "title": title, "sports": sports,
            "rule_class": "restriction" if restriction else "plan", "set_by": "athlete" if n % 4 else NOT_STATED,
            "review_on": ("standing", NOT_STATED, "2026-11-25")[n % 3], "limit": limit,
            "reason": _text(size, f"why {n}"), "lifts_when": _text(size, f"lifts {n}"),
            **({"protects": _text(size, f"protects {n}"), "missing_report": NOT_STATED} if restriction else {}),
        })
    return out


def _gates(rules: list[str], phases: list[str]) -> list[dict]:
    size = _share("gate", 3)
    out = []
    for n in range(COUNTS["gate"]):
        decided = n >= 8  # twenty-one were decided before the import
        out.append({
            "kind": "gate", "title": f"Gate {n}", "about": rules[2] if n == 0 else phases[n % len(phases)],
            "check": _text(size, f"check {n}"), "if_pass": _text(size, f"pass {n}"),
            "if_not": _text(size, f"else {n}"), "status": "passed" if decided else "open",
            **({"evidence": NOT_STATED, "after_the_fact": True} if decided else {}),
        })
    return out


def _weeks() -> list[dict]:
    out = []
    for n in range(COUNTS["week"]):
        monday = THIS_MONDAY + dt.timedelta(days=7 * (n - 4))
        year, week, _ = monday.isocalendar()
        out.append({
            "kind": "week", "status": "set", "week": f"{year}-W{week:02d}", "role": "hold",
            "intent": _text(_share("week"), f"intent {n}"),
            **({"after_the_fact": True} if n < 4 else {}),
        })
    return out


def _hypotheses() -> list[dict]:
    size = _share("hypothesis", 3)
    out = []
    for n in range(COUNTS["hypothesis"]):
        closed = n >= 9
        out.append({
            "kind": "hypothesis", "status": "inconclusive" if closed else "open", "check_on": NOT_STATED,
            "claim": _text(size, f"claim {n}"), "evidence": _text(size, f"evidence {n}"),
            "would_change": _text(size, f"change {n}"), "measures": [{"measure": "load_model"}],
            **({"outcome": NOT_STATED, "after_the_fact": True} if closed else {}),
        })
    return out


def _asks(hypotheses: list[str]) -> list[dict]:
    return [{
        "kind": "ask", "status": "open", "question": _text(_share("ask"), f"question {n}"),
        "waits_on": "athlete" if n % 2 else NOT_STATED, "hypotheses": [hypotheses[n]],
    } for n in range(COUNTS["ask"])]


def _reviews_and_notes(phases: list[str]) -> list[dict]:
    reviews = [{
        "kind": "review", "status": "written", "about": phases[n],
        "on": (TODAY - dt.timedelta(days=n + 1)).isoformat(), "after_the_fact": True,
        "what_happened": _text(_share("review"), f"happened {n}"),
    } for n in range(COUNTS["review"])]
    notes = [{
        "kind": "note", "status": "open", "title": f"Note {n}", "text": _text(_share("note"), f"note {n}"),
    } for n in range(COUNTS["note"])]
    return reviews + notes


class _Import:
    """The athlete's Claude doing the import: one call per batch, the token of each write used next."""

    def __init__(self) -> None:
        self.token = self.call("plan_brief", {})["brief_token"]
        self.writes: list[str] = []
        self.last: dict = {}

    def call(self, name: str, args: dict) -> dict:
        return mcp_call(SUBJECT, name, args, fill_brief=False)

    def read(self, kind: str) -> list[dict]:
        """Every page of one kind, as the prompt's third step reads it."""
        items, after = [], None
        while True:
            out = self.call("plan_items", {"kind": kind, **({"after": after} if after else {})})
            items += out["items"]
            after = out.get("next")
            if after is None:
                return items

    def write(self, contents: list[dict]) -> list[str]:
        ids: list[str] = []
        for start in range(0, len(contents), ITEMS_MAX):
            self.last = {
                "items": [{"item_yaml": yaml.safe_dump(content, sort_keys=False), "base_revision": "new"}
                          for content in contents[start:start + ITEMS_MAX]],
                "brief": self.token, "reason": f"import batch {len(self.writes) + 1}",
            }
            out = self.call("put_plan_items", self.last)
            assert [item["status"] for item in out["items"]] == ["created"] * len(self.last["items"])
            assert not [w for w in out["warnings"] if w["code"] != "DUPLICATE_TEXT"], out["warnings"]
            self.writes.append(out["write_id"])
            self.token = out["brief_token"]
            ids += [item["id"] for item in out["items"]]
        return ids


def _live(items: list[dict]) -> list[dict]:
    """What a resume counts as already there: not what an undo withdrew."""
    return [item for item in items if pi.load_item_yaml(item["item_yaml"])["status"] != "withdrawn"]


def _undo_correct_and_rewrite(
    imported: _Import, week_write: str, episode_write: str, episodes: list[dict],
) -> list[str]:
    """A batch undone, then put right. A week keeps its key, so it is an edit of its withdrawn item
    (a past one too, still flagged and unstamped); any other kind is written again as new items."""
    imported.call("plan_revert", {"write_id": week_write, "reason": "the weeks were wrong"})
    imported.token = imported.call("plan_brief", {})["brief_token"]
    undone = imported.read("week")
    assert len(undone) == COUNTS["week"] and _live(undone) == []
    edits = []
    for n, item in enumerate(undone):
        content = {**pi.load_item_yaml(item["item_yaml"]), "status": "set", "intent": f"corrected intent {n}"}
        edits.append({"item_yaml": yaml.safe_dump(content, sort_keys=False), "base_revision": item["base_revision"]})
    out = imported.call("put_plan_items", {"items": edits, "brief": imported.token, "reason": "the weeks, corrected"})
    assert {item["status"] for item in out["items"]} == {"updated"}
    assert not [item for item in out["items"] if item["measures"]], "a corrected week carries no stamp"
    imported.token = out["brief_token"]
    assert len(_live(imported.read("week"))) == COUNTS["week"]
    # Written once more, as a resume would: every one is there, and nothing hands out a token.
    again = [{"item_yaml": yaml.safe_dump(
        {k: v for k, v in pi.load_item_yaml(edit["item_yaml"]).items() if k != "id"}, sort_keys=False),
        "base_revision": "new"} for edit in edits]
    out = imported.call("put_plan_items", {"items": again, "brief": imported.token, "reason": "the weeks, again"})
    assert {item["status"] for item in out["items"]} == {"existing"} and "brief_token" not in out

    undone_batch = imported.call("plan_revert", {"write_id": episode_write, "reason": "the episodes were wrong"})
    imported.token = imported.call("plan_brief", {})["brief_token"]
    assert _live(imported.read("episode")) == []
    rewritten = imported.write(episodes)
    assert not {item["id"] for item in undone_batch["items"]} & set(rewritten)
    return rewritten


@pytest.mark.timeout(300)
@pytest.mark.parametrize("rules_in_force", [RULES_IN_FORCE, PRUNED_RULES_IN_FORCE])
def test_the_import_works_at_real_size(rules_in_force):
    athlete = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=True):
        imported = _Import()

        # The prompt's order; a child is written after the call that returned its parent's id.
        facts = imported.write(_facts())
        episode_batch = _episodes(facts)
        imported.write(episode_batch)
        episode_write = imported.writes[-1]
        ids = imported.write(_goals() + _phases())
        phases = ids[COUNTS["goal"]:]
        rules = imported.write(_rules(rules_in_force))
        gates = imported.write(_gates(rules, phases))
        imported.write(_weeks())
        week_write = imported.writes[-1]
        hypotheses = imported.write(_hypotheses())
        imported.write(_asks(hypotheses))
        imported.write(_reviews_and_notes(phases))
        assert len(set(imported.writes)) == len(imported.writes)

        # A dropped answer: the token it carried is stale; sent again with a current one, the batch
        # finds every item there and writes nothing.
        refused = mcp_result(SUBJECT, "put_plan_items", imported.last, fill_brief=False)
        assert refused.is_error and refused.output.startswith("ERROR: STALE_BRIEF: ")
        current = imported.call("plan_brief", {})["brief_token"]
        again = imported.call("put_plan_items", {**imported.last, "brief": current})
        assert {item["status"] for item in again["items"]} == {"existing"} and again["write_id"] is None
        assert "brief_token" not in again

        # The undo of a batch, and the undo undone: the same items back, none twice.
        last = imported.writes[-1]
        undone = imported.call("plan_revert", {"write_id": last, "reason": "the batch was wrong"})
        assert {item["status"] for item in undone["items"]} == {"withdrawn"}
        assert len(undone["items"]) == len(imported.last["items"])
        back = imported.call("plan_revert", {"write_id": undone["write_id"], "reason": "it was right after all"})
        assert back["changed"] is True

        rewritten = _undo_correct_and_rewrite(imported, week_write, episode_write, episode_batch)

        # What a resume reads: each kind's count on every page, the withdrawn ones not counted as there.
        for kind, count in COUNTS.items():
            items = imported.read(kind)
            assert len({item["id"] for item in items}) == len(items), kind
            assert len(_live(items)) == count and all(item["base_revision"] != "new" for item in items), kind
        with use_athlete(athlete), open_session() as session:
            stored = dict(session.execute(select(PlanItem.kind, func.count()).group_by(PlanItem.kind)).all())
            withdrawn = session.execute(
                select(func.count()).select_from(PlanItem).where(PlanItem.status == "withdrawn")).scalar_one()
        assert stored == {**COUNTS, "episode": COUNTS["episode"] * 2} and withdrawn == COUNTS["episode"]

        served = imported.call("plan_brief", {})
        # Unchanged and uncut: each limit whole on its own line, the sports as written.
        for limit in (SUB_SPORT, UNSTATED_SPORTS, PAIRED):
            assert f"limit: {limit}" in served["brief"].split("\n"), limit
        header = next(line for line in served["brief"].split("\n") if line.startswith(f"{rules[1]} restriction"))
        assert f" · {NOT_STATED} · review" in header
        assert all(f"{rule} " in served["brief"] for rule in rules[:rules_in_force])
        assert all(f"{item} " in served["brief"] for item in [*rewritten, *gates[:8]])  # the eight still open

        with use_athlete(athlete), open_session() as session:
            brief = build_brief(session, today=TODAY, measure_reader=print_measure, dose_reader=brief_dose,
                                block_reader=brief_block)
            started = time.perf_counter()
            page = build_plan_page(session, as_of=TODAY, generated_at=CLOCK)
            body = page.model_dump_json()
            page_seconds = time.perf_counter() - started

    print(f"rehearsal at {rules_in_force} rules in force: {sum(COUNTS.values())} items in {len(imported.writes)} "
          f"batches; brief {served['chars']:,} "
          f"chars (never-cut {brief.fixed_chars:,}, mark {FIXED_MARK_CHARS:,}, over_budget {served['over_budget']}, "
          f"cuts {brief.cut}); Plan page {page_seconds * 1000:.0f} ms, {len(body):,} bytes", file=sys.stderr)
    assert brief.fixed_chars <= FIXED_MARK_CHARS and served["over_budget"] is False
    assert len(page.rules) == rules_in_force and page.unreadable == 0
    assert page_seconds < 5  # far over the measured time: a build that went quadratic, not a slow runner
