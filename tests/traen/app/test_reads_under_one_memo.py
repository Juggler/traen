"""A tool's request memo and the way its reads are made change how fast it answers, never what
(the speed piece, WORKLOG D179).

The memo (``traen.memo.analytics_memo``) shares the reads one call repeats: the threshold
pipeline's candidates and workout scan, each stream decoded for the provisional LTHR, the plan
weeks, the week summaries, the activity history. Under it a read is made one of two ways: a
whole table read once and sliced, or each window read once (``bounded_reads``), which the tools
that read a few days, a week or one session use. Each test here calls a tool three ways (as it
runs, under its memo with whole-table reads, and with no memo of its own, a memo a reader inside
it enters for itself kept) on the screen gallery's athlete (a plan above the sessions, done
sessions matched to recordings with streams, thresholds, wellness), with the clock held, and
holds the three answers equal. ``scripts/perf/tool_bench.py --compare`` holds the same on years
of history.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import sys

import pytest
import time_machine
import yaml

from tests.traen.e2e import gallery_seed
from traen.app.surface import use_tool_caller
from traen.db.tenancy import use_subject

EMAIL = "memo-reads@example.invalid"


@pytest.fixture
def athlete(shared_seed):
    """The gallery athlete, seeded once for every test here until one writes (the item write)."""
    shared_seed(gallery_seed.seed_gallery_athlete, EMAIL, plan_items=True, week_states=True, fixed_weeks=True)
    with time_machine.travel(dt.datetime.now(dt.UTC), tick=False), use_subject(EMAIL), use_tool_caller("mcp"):
        yield


def _replace(patch, name: str, stand_in) -> None:
    """``traen.memo``'s ``name`` replaced, there and in every tools module that imported it."""
    import traen.memo as memo

    real = getattr(memo, name)
    for module in [memo, *(m for key, m in sys.modules.items() if key.startswith("traen.app.tools"))]:
        if getattr(module, name, None) is real:
            patch.setattr(module, name, stand_in)


@contextlib.contextmanager
def whole_table_reads(monkeypatch):
    """The tool's memo as it is, its reads made from whole tables (``bounded_reads`` does nothing)."""
    with monkeypatch.context() as patch:
        _replace(patch, "bounded_reads", contextlib.nullcontext)
        yield


@contextlib.contextmanager
def no_memo_of_its_own(monkeypatch):
    """The tool's own memo (the first one entered) is no memo; any entered inside it is the real one."""
    import traen.memo as memo

    real = memo.analytics_memo
    entered = []

    @contextlib.contextmanager
    def first_left_out():
        if entered:
            with real():
                yield
            return
        entered.append(True)
        yield

    with whole_table_reads(monkeypatch), monkeypatch.context() as patch:
        _replace(patch, "analytics_memo", first_left_out)
        yield
    assert entered, "the tool entered no memo"


def _progressed_week() -> str:
    monday = dt.date.fromisoformat(gallery_seed.fixed_monday(EMAIL, "progressed"))
    return f"{monday.isocalendar().year}-W{monday.isocalendar().week:02d}"


READS = [
    # The dose of this week and next, the audit's figures: the shared reads.
    ("plan_brief", {}, lambda a: ":\nsport\tsessions\tplanned_min\tplanned_load" in a["brief"]),
    ("athlete_overview", {}, lambda a: a["sections"] == ["coverage", "thresholds", "yearly", "weekly", "daily"]),
    ("athlete_overview", {"sections": ["all"]}, lambda a: "other_sections" not in a),
    ("week_review", {"detail": True}, lambda a: a["planned"]["sessions"]),
    # A past week by its label: the seed's fixed progressed week, since "last" is planned only on the
    # weekdays the board's first days reach back into it (Monday to Friday).
    ("week_review", lambda: {"iso_week": _progressed_week()}, lambda a: a["planned"]["sessions"]),
    ("plan_audit", {}, lambda a: a["weeks"]),
    ("thresholds", {}, lambda a: a["anchors"]),
    ("training_forecast", {}, lambda a: a["anchors"]),
    ("session_structure", {"activity_key": gallery_seed.RIDE_KEY}, lambda a: a["segments"]),
    # Its adherence reads the week's matching and the day's anchors under its memo.
    ("activity_detail", {"activity_key": gallery_seed.RIDE_KEY}, lambda a: a["activity_key"]),
    ("session_stats", {"activity_key": gallery_seed.RIDE_KEY, "segments": ["steady"],
                       "channels": ["power", "hr"], "stats": ["mean", "sd", "time_in_band"]},
     lambda a: a["rows"]),
    # Optional tools whose memo or bounds the entry changed (traen.app.tools.entry).
    # The gallery holds no intent-classified session: its substance is the anchor notes, the memo's part.
    ("benchmarks", {"sport": "bike"}, lambda a: a["notes"]),
    ("session_series", {"activity_key": gallery_seed.RIDE_KEY, "channels": ["power", "hr"], "window": ["steady"]},
     lambda a: a["points"]),
    ("session_kinetics", {"activity_key": gallery_seed.RIDE_KEY, "segment": "steady", "channel": "hr"},
     lambda a: a["status"] == "ok"),
    ("session_compare", {"activity_key": gallery_seed.RIDE_KEY, "a": "steady", "b": "steady",
                         "channels": ["power", "hr"], "stats": ["mean"]}, lambda a: a["deltas"]),
]


@pytest.mark.parametrize(("tool", "kwargs", "substance"), READS)
def test_a_read_answers_the_same_however_its_reads_are_made(athlete, monkeypatch, tool, kwargs, substance):
    from traen.app import tools

    fn = dict([*tools.iter_tools(), *tools.iter_optional_tools()])[tool]
    kwargs = kwargs() if callable(kwargs) else kwargs
    answer = fn(**kwargs)
    with whole_table_reads(monkeypatch):
        whole = fn(**kwargs)
    with no_memo_of_its_own(monkeypatch):
        bare = fn(**kwargs)

    assert substance(answer)
    assert answer == whole == bare


def test_an_item_write_answers_the_same_however_its_reads_are_made(athlete, monkeypatch):
    """``put_plan_items`` under its memo: the anchors a text's numbers are checked against, read once
    for the call. Each write rewrites one rule, alternately, so that each lands a revision."""
    from traen.app import tools

    def rewrite(limit: str) -> dict:
        token = tools.plan_brief()["brief_token"]
        (item,) = tools.plan_items(ids=["i_galrulerest1"])["items"]
        content = yaml.safe_load(item["item_yaml"]) | {"limit": limit}
        answer = tools.put_plan_items(
            items=[{"item_yaml": yaml.safe_dump(content, sort_keys=False), "base_revision": item["base_revision"]}],
            brief=token, reason="Made-up reason.")
        assert [o["status"] for o in answer["items"]] == ["updated"]
        # What each revision makes new: its id, the item's revision, the brief's stamp.
        return {key: value for key, value in answer.items() if key not in ("write_id", "brief_token")} | {
            "items": [o | {"base_revision": None} for o in answer["items"]]}

    one, other = "Flat or uphill only, no repeat over 3 minutes.", "Flat or uphill only; no repeat over 3 minutes."
    answer = rewrite(one)
    with whole_table_reads(monkeypatch):
        whole = rewrite(other)
    with no_memo_of_its_own(monkeypatch):
        bare = rewrite(one)

    assert answer["warnings"]
    assert answer == whole == bare
