"""A write whose only difference from the stored row is a derived value is not a change
(session stimulus W3e and W1b; the owner's ruling of 2026-10-02: "no, does not need to
count as change").

A plan write derives a run, bike or swim session's minutes (W3e) and its effective
intensity (W1b) against the anchors in force. When the anchors change, a faithful
resubmission stores different derived values with nothing authored moving. It is
compared with the stored session AS THIS WRITE WOULD STORE IT (``traen.coach.derived``):

- no revision and ``changed=False``, the refreshed values stored quietly on a session still to
  come, while a past or done one keeps the values it holds (the record, ``traen.coach.past_guard``);
  neither is refused;
- the comparison is like with like: reps added are still the author's change;
- the drift read compares the row's derived values as its latest revision holds them.

And the other direction: an authored change to any content field is never derived-only
(the property test below). (The decisions rule, the authority table and the evidence gate
this also held went with the in-app agents' governance, 2026-10-29.)
"""

from __future__ import annotations

import copy
import datetime as dt
import itertools
import json
from collections.abc import Iterator

import pytest
import time_machine
from sqlalchemy import func, select

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session_dict, warmup, week_text
from tests.traen.plan_brief_token import current_brief
from tests.traen.plan_seed import seed_macro, seed_week, write_week
from traen.analytics import zones_view
from traen.analytics.forecast.estimator import minutes_to_store
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.app.surface import use_tool_caller
from traen.app.tools import plan as plan_tools
from traen.coach.derived import (
    WriteAnchors,
    baseline,
    derive_duration_into,
    derive_intensity_into,
)
from traen.coach.write import PastOrDoneRefused, session_content
from traen.db.coach_models import PlanRevision, PlanSession
from traen.db.context import use_athlete
from traen.db.scoped import get_plan_session
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.plan.drift import since_authored
from traen.plan.schema import PlannedSession
from traen.plan.session_change import change_kind

ISO = "2026-W28"
#: Two anchor snapshots: the second is the first after a new threshold pace, CSS and FTP.
P1 = {"threshold_speed": 4.0, "css": 1.0, "ftp": 250.0}
P2 = {"threshold_speed": 4.4, "css": 1.1, "ftp": 280.0}


# ── the sessions ──────────────────────────────────────────────────────────────


def _distance_run(sid: str = "s_dvo0000001", *, day: str = "tue", reps: int = 3, minutes: float | None = 60,
                  label: str = "easy") -> dict:
    """3 x 3 000 m at threshold pace, labelled easy: its minutes and its effective
    intensity both need the pace anchor."""
    return session_dict("run", label, warmup(), rep(reps, seg(m=3000, pct=100), rest(min_=3)), cooldown(),
                        sid=sid, day=day, minutes=minutes, title="Track reps")


def _offset_swim(sid: str = "s_dvo0000002", **kw) -> dict:
    """2 000 m at CSS + 5 s/100 m: its minutes need the CSS."""
    return session_dict("swim", "aerobic_endurance", seg(m=400, pct=80, intent="warmup"),
                        seg(m=2000, offset="+5s/100m"), sid=sid, minutes=50, **kw)


def _bike_set(sid: str = "s_dvo0000003", **kw) -> dict:
    """2 x 30 min at 90 % FTP: time-based, so a new FTP moves neither value."""
    return session_dict("bike", "sweet_spot", warmup(), rep(2, seg(min_=30, pct=90), rest(min_=5)), cooldown(),
                        sid=sid, minutes=90, **kw)


def _rich_run(sid: str = "s_dvo0000004") -> dict:
    """A run carrying optional fields too, so the property test reaches them."""
    session = _distance_run(sid)
    structure = session["prescription"]["session_structure"]
    structure[1]["children"][0]["description"] = "on the track, lane one"
    structure[1]["children"][1]["recovery"] = {"style": "jog", "guidance": "easy jog to the line"}
    structure[1]["children"][0]["targets"]["cadence_spm"] = {"min": 170, "max": 180}
    session["prescription"]["general_info"]["estimated_distance_km"] = 13.0
    session["export_to_garmin"] = True
    return session


def _written(submitted: dict, anchors: WriteAnchors | None) -> dict:
    """What a write stores for ``submitted`` against ``anchors``: the write's own derivation
    and its own content shape."""
    raw = copy.deepcopy(submitted)
    model = PlannedSession.model_validate(raw)
    derive_duration_into(model, raw["prescription"], anchors)
    derive_intensity_into(model, raw["prescription"], anchors)
    return {"id": model.id, **session_content(ISO, 0, model, raw["prescription"])}


def _round_trip(stored: dict) -> dict:
    """What the round-trip reads hand an author back: the stored session without its week
    position and without the effective intensity."""
    out = {k: copy.deepcopy(v) for k, v in stored.items() if k not in ("iso_week", "ordinal")}
    out["prescription"]["general_info"].pop("effective_intensity", None)
    return out


def _general(content: dict) -> dict:
    return content["prescription"]["general_info"]


# ── [W3e] the comparison: a derived-only difference is not a change ───────────


@pytest.mark.parametrize("maker", [_distance_run, _offset_swim, _bike_set, _rich_run])
@pytest.mark.parametrize(("before", "after"), [({}, {}), (P1, P1), (P1, P2), (P2, P1), ({}, P1), (P1, {})])
def test_an_unchanged_resubmission_is_never_an_authored_change(maker, before, after):
    """The resubmission is the round-trip read: the stored content, minutes as stored, the
    effective intensity left out."""
    submitted = maker()
    stored = _written(submitted, (before, {}))
    written = _written(_round_trip(stored), (after, {}))
    like = baseline(stored, (after, {}))
    assert change_kind(stored, written, like) in ("none", "derived")
    assert like == written


def test_a_new_anchor_alone_is_a_derived_difference_with_no_load_move():
    stored = _written(_distance_run(), (P1, {}))
    written = _written(_distance_run(), (P2, {}))
    assert _general(stored)["estimated_duration_minutes"] != _general(written)["estimated_duration_minutes"]
    like = baseline(stored, (P2, {}))
    assert change_kind(stored, written, like) == "derived"


def test_reps_added_still_move_load_like_for_like():
    """The gate compares the stored structure's minutes under the write's anchors with the
    new derived minutes: one more 3 000 m rep is the author's load, whatever the anchor did."""
    stored = _written(_distance_run(reps=3), (P1, {}))
    written = _written(_distance_run(reps=4), (P2, {}))
    like = baseline(stored, (P2, {}))
    assert change_kind(stored, written, like) == "authored"
    minutes_like, minutes_now = _general(like)["estimated_duration_minutes"], _general(written)[
        "estimated_duration_minutes"]
    assert minutes_now > minutes_like  # one rep more, at the same pace


def test_a_typed_value_the_ladder_leaves_standing_is_authored_content():
    """No pace anchor: the reps cannot be timed, so the typed minutes stand on both sides,
    and changing them is the author's change. With an anchor the ladder derives them, and a
    typed value is not content."""
    stored = _written(_distance_run(minutes=60), ({}, {}))
    retyped = _written(_distance_run(minutes=70), ({}, {}))
    assert _general(stored)["estimated_duration_minutes"] == 60
    like = baseline(stored, ({}, {}))
    assert change_kind(stored, retyped, like) == "authored"
    assert (_general(like)["estimated_duration_minutes"], _general(retyped)["estimated_duration_minutes"]) == (60, 70)

    resolved = _written(_distance_run(minutes=60), (P1, {}))
    retyped = _written(_distance_run(minutes=70), (P1, {}))
    assert change_kind(resolved, retyped, baseline(resolved, (P1, {}))) == "none"


# ── [W1b] the effective intensity is derived content too ──────────────────────


def test_a_new_anchor_that_makes_the_structure_hard_is_a_derived_difference():
    """Without the pace the reps cannot be read and the label's easy stands; with it they
    read hard, so the session becomes key. Nothing authored moved."""
    stored = _written(_distance_run(), ({}, {}))
    written = _written(_distance_run(), (P1, {}))
    assert (_general(stored)["effective_intensity"], _general(written)["effective_intensity"]) == ("easy", "hard")
    like = baseline(stored, (P1, {}))
    assert change_kind(stored, written, like) == "derived"


def test_a_stored_row_from_before_the_backfill_is_compared_like_for_like():
    """A row written before W1b carries no field. The write derives one; that alone is no
    change, and a structural edit still is."""
    stored = _written(_distance_run(), (P1, {}))
    del _general(stored)["effective_intensity"]
    written = _written(_distance_run(), (P1, {}))
    like = baseline(stored, (P1, {}))
    assert change_kind(stored, written, like) == "derived"
    edited = _written(_distance_run(reps=4), (P1, {}))
    assert change_kind(stored, edited, like) == "authored"


# ── [W3e] the property: an authored change is never derived-only ──────────────

#: Alternatives a mutation may try for a value whose type is a closed vocabulary.
_ALTERNATIVES: dict[str, tuple[str, ...]] = {
    "easy": ("long", "recovery"), "sweet_spot": ("endurance", "threshold"),
    "aerobic_endurance": ("threshold", "recovery"),
    "work": ("recovery", "warmup"), "warmup": ("work",), "cooldown": ("work",), "recovery": ("work",),
    "time": ("distance", "open"), "distance": ("time", "open"), "segment": ("block",), "repeat": ("block",),
    "threshold_pace": ("css", "ftp"), "ftp": ("lthr_bike",), "css": ("threshold_pace",),
    "tue": ("wed", "2026-07-08"), "jog": ("walk", "standing"),
    "run": ("bike",), "bike": ("run",), "swim": ("run",),
}
#: The derived values: the property excludes them and the tests above pin them.
_DERIVED_PATHS = {("prescription", "general_info", "estimated_duration_minutes"),
                  ("prescription", "general_info", "effective_intensity")}


def _paths(node: object, path: tuple = ()) -> Iterator[tuple[tuple, object]]:
    yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _paths(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _paths(value, (*path, index))


def _get(node: object, path: tuple) -> object:
    for step in path:
        node = node[step]  # type: ignore[index]
    return node


def _candidates(value: object) -> list[object]:
    if isinstance(value, bool):
        return [not value]
    if isinstance(value, int):
        return [value + 1, value - 1]
    if isinstance(value, float):
        return [round(value * 1.1 + 1, 3), round(value * 0.9, 3)]
    if isinstance(value, str):
        return [f"{value} (edited)", *_ALTERNATIVES.get(value, ())]
    return []


def _mutations(session: dict) -> Iterator[tuple[tuple, str, dict]]:
    """Every single edit of a session an author could submit: each leaf changed, each key
    removed, each list grown and shrunk. ``id`` is the session's identity, not content."""
    for path, value in list(_paths(session)):
        if not path or path == ("id",) or path in _DERIVED_PATHS:
            continue
        parent, key = path[:-1], path[-1]
        for candidate in _candidates(value):
            edited = copy.deepcopy(session)
            _get(edited, parent)[key] = candidate
            yield path, f"set {candidate!r}", edited
        if isinstance(key, str):
            edited = copy.deepcopy(session)
            del _get(edited, parent)[key]
            yield path, "removed", edited
        if isinstance(value, list) and value:
            grown = copy.deepcopy(session)
            _get(grown, path).append(copy.deepcopy(value[-1]))
            yield path, "grown", grown
            if len(value) > 1:
                shrunk = copy.deepcopy(session)
                _get(shrunk, path).pop()
                yield path, "shrunk", shrunk
    for key, value in (("purpose", "an added purpose"), ("export_zwo", True)):
        if key not in session:
            edited = copy.deepcopy(session)
            edited[key] = value
            yield (key,), "added", edited


@pytest.mark.parametrize("maker", [_distance_run, _offset_swim, _bike_set, _rich_run])
@pytest.mark.parametrize(("before", "after"), [({}, {}), (P1, P1), (P1, P2), ({}, P1)])
def test_an_authored_change_to_any_content_field_is_never_derived_only(maker, before, after):
    """A bug in this direction would let an authored change land with no revision, so every
    single edit that still validates is tried, under an unchanged and a changed anchor set:
    each is an authored change for the revision."""
    original = maker()
    stored = _written(original, (before, {}))
    like = baseline(stored, (after, {}))
    unchanged = _written(original, (after, {}))
    tried: set[tuple] = set()
    for path, how, edited in _mutations(original):
        try:
            written = _written(edited, (after, {}))
        except ValueError:  # it no longer validates, so no write could store it
            continue
        if written == unchanged:  # an edit the store cannot see (a key removed at its default)
            continue
        tried.add(path[:2])
        where = f"{'.'.join(map(str, path))} {how}"
        assert change_kind(stored, written, like) == "authored", where
    # Every authored part of a session was reached: its day, sport, title, purpose and
    # export flags, and the prescription's description, general info and structure.
    for part in [("day",), ("title",), ("purpose",), ("prescription", "description"),
                 ("prescription", "general_info"), ("prescription", "session_structure")]:
        assert part in tried, part


def test_another_sport_is_an_authored_change():
    stored = _written(_distance_run(sid="s_dvo0000009"), (P1, {}))
    ride = _bike_set(sid="s_dvo0000009", day="tue")
    written = _written(ride, (P1, {}))
    like = baseline(stored, (P1, {}))
    assert change_kind(stored, written, like) == "authored"


# ── [W3e] the construction behind the property (the phase-4 review, P4-10) ────

#: A declared zone-set change, beside the anchor changes: every bound moved a little.
_MOVED_ZONES = {
    ("bike", "power"): [{"name": n, "lower": lo, "upper": hi} for n, lo, hi in (
        ("Z1", 0.0, 0.56), ("Z2", 0.56, 0.76), ("Z3", 0.76, 0.91), ("Z4", 0.91, 1.06), ("Z5", 1.06, 1.21),
        ("Z6", 1.21, None))],
    ("run", "pace"): [{"name": n, "lower": lo, "upper": hi} for n, lo, hi in (
        ("Z1", 0.0, 0.80), ("Z2", 0.80, 0.89), ("Z3", 0.89, 0.95), ("Z4", 0.95, 1.0), ("Z5a", 1.0, 1.04),
        ("Z5b", 1.04, 1.12), ("Z5c", 1.12, None))],
}
_INVARIANT_PAIRS = [(({}, {}), (P1, {})), ((P1, {}), (P2, {})), ((P2, {}), (P1, {})), ((P1, {}), ({}, {})),
                    ((P1, {}), (P1, _MOVED_ZONES)), ((P1, _MOVED_ZONES), (P2, {}))]


def _changed_paths(a: object, b: object, path: tuple = ()) -> list[tuple]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[tuple] = []
        for key in set(a) | set(b):
            out += [(*path, key)] if key not in a or key not in b else _changed_paths(a[key], b[key], (*path, key))
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [p for i, (x, y) in enumerate(zip(a, b, strict=True)) for p in _changed_paths(x, y, (*path, i))]
    return [] if a == b else [path]


def _by_rpe(steps: list) -> list:
    """The same structure with every work segment targeted by RPE, as the weekly author
    mostly writes it."""
    steps = json.loads(json.dumps(steps))

    def walk(nodes: list) -> None:
        for node in nodes:
            if node.get("type") == "segment" and node.get("intent") == "work":
                node["targets"] = {"rpe": {"min": 4, "max": 6}}
            walk(node.get("children") or [])

    walk(steps)
    return steps


#: One session per node shape the derivation walks: a time repeat, distance reps on a pace anchor,
#: a swim offset from CSS, a repeat inside a repeat, one continuous step, and a test protocol.
_SHAPES = [
    ("bike repeat", "bike", "threshold", [warmup(), rep(3, seg(min_=15, pct=100), rest(min_=4)), cooldown()], {}),
    ("run distance reps", "run", "threshold", [warmup(), rep(8, seg(m=1000, pct=100), rest(min_=1)), cooldown()],
     {}),
    ("swim offset", "swim", "aerobic_endurance",
     [seg(m=400, pct=80, intent="warmup"), rep(8, seg(m=200, offset="+5s/100m"), rest(sec=20))], {}),
    ("nested block", "bike", "vo2max",
     [warmup(), rep(3, rep(10, seg(sec=30, pct=120), rest(sec=30)), rest(min_=5)), cooldown()], {}),
    ("continuous", "run", "easy", [seg(min_=60, zone="Z2")], {}),
    ("test protocol", "bike", "test", [warmup(), seg(min_=20, pct=105), cooldown()],
     {"test_protocol_id": "ftp_20min"}),
]


@pytest.mark.parametrize(("name", "sport", "workout_type", "steps", "info"), _SHAPES, ids=[s[0] for s in _SHAPES])
def test_the_baseline_changes_nothing_but_the_two_derived_values(name, sport, workout_type, steps, info):
    """``change_kind`` reads "derived" only when the written content equals ``baseline``;
    ``baseline`` re-derives the stored content under the write's anchors and touches nothing
    but the minutes and the effective intensity. So a written content can equal it only if
    every authored field equals the stored one, which is why an authored change is never
    derived-only, whatever the edit. Held here on one session per node shape, as authored and
    by RPE, with and without typed minutes, under anchor and zone-set changes and a failed
    read; an unchanged resubmission is never authored."""
    for structure, minutes in itertools.product((steps, _by_rpe(steps)), (None, 63.0)):
        submitted = session_dict(sport, workout_type, *structure, minutes=minutes)
        submitted["prescription"]["general_info"].update(info)
        for before, after in _INVARIANT_PAIRS:
            stored = _written(submitted, before)
            like = baseline(stored, after)
            stray = [p for p in _changed_paths(stored, like) if p not in _DERIVED_PATHS]
            assert stray == [], (name, minutes, stray)
            again = _written(_round_trip(stored), after)
            assert change_kind(stored, again, like) in ("none", "derived"), (name, minutes)


# ── [W3e] through the tools: revision, push, drift ──

SUBJECT = "derived-only@example.com"
UTC = dt.timezone.utc
#: Monday 2026-09-21: this week is 2026-W39 (the daily's), the next 2026-W40 (the weekly's).
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
#: Later that Monday: a write after the seed, so the drift read orders it after the authoring.
LATER = CLOCK + dt.timedelta(hours=2)
#: Wednesday of the same week: Monday and Tuesday are past.
WEDNESDAY = dt.datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
THIS_WEEK, NEXT_WEEK = "2026-W39", "2026-W40"
MON_RUN, THU_RIDE, NEXT_RUN, NEXT_RIDE = "s_dvo0000011", "s_dvo0000012", "s_dvo0000013", "s_dvo0000014"

MACRO_YAML = """\
athlete_profile:
  name: "Test Athlete"
goal_races:
  - name: "Autumn 10k"
    date: "2026-11-15"
    priority: A
    sport: running
blocks:
  - name: "Base"
    start_date: "2026-09-21"
    end_date: "2026-10-18"
    focus: aerobic_base
    purpose: "aerobic base"
weekly_availability: {mon: 3.0, tue: 3.0, wed: 3.0, thu: 3.0, fri: 3.0, sat: 4.0, sun: 4.0}
"""


class _Anchors:
    """The anchors in force, as every write reads them (``zones_view.anchor_reader``)."""

    def __init__(self) -> None:
        self.profile: dict = dict(P1)

    def reader(self, engine=None, **_):
        return lambda: AnchorSnapshot.from_values(dict(self.profile))


@pytest.fixture
def anchors(monkeypatch) -> _Anchors:
    state = _Anchors()
    monkeypatch.setattr(zones_view, "anchor_reader", state.reader)
    return state


def _this_week(**run) -> str:
    return week_text(_distance_run(MON_RUN, day="mon", **run), _bike_set(THU_RIDE, day="thu"), iso_week=THIS_WEEK)


def _next_week(**run) -> str:
    return week_text(_distance_run(NEXT_RUN, day="tue", **run), _bike_set(NEXT_RIDE, day="thu"),
                     iso_week=NEXT_WEEK)


@pytest.fixture
def aid(anchors):
    """Two weeks on record, written by the core write under the first anchors."""
    athlete = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_macro(MACRO_YAML, reason="seed the season")
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        for text in (_this_week(), _next_week()):
            seed_week(text, reason="seed")
    return athlete


def _state(aid) -> tuple[int, dict[str, int]]:
    with use_athlete(aid), open_session() as s:
        revisions = s.execute(select(func.count()).select_from(PlanRevision)).scalar_one()
        rows = {r.id: r.revision for r in s.execute(select(PlanSession)).scalars()}
    return revisions, rows


def _stored(aid, sid: str) -> dict:
    with use_athlete(aid), open_session() as s:
        return dict(get_plan_session(s, sid).prescription["general_info"])


def _drift(aid, iso_week: str):
    with use_athlete(aid), open_session() as s:
        live = list(s.execute(select(PlanSession).where(PlanSession.iso_week == iso_week)).scalars())
        return since_authored(s, iso_week, live)


def _expected_minutes(session: dict, profile: dict) -> float:
    return minutes_to_store(PlannedSession.model_validate(session), profile, {})


# ── [W1b] through the tools: the effective intensity, and rows from before the backfill ──


def _strip_field(aid, session_ids: list[str]) -> None:
    """Make stored rows look as they did before W1b: no derived field, no revision."""
    from sqlalchemy import update

    with use_athlete(aid), open_session() as s:
        for sid in session_ids:
            prescription = json.loads(json.dumps(get_plan_session(s, sid).prescription))
            prescription["general_info"].pop("effective_intensity", None)
            s.execute(update(PlanSession).where(PlanSession.id == sid).values(prescription=prescription))
        s.commit()


# ── [W3e/W1b] a calling surface's write: what the store records ──────────────────
#
# The same resubmissions through ``put_sessions``: the revision, the stored
# derived values, the drift read and the past/done guard.


def _rewrite(iso_week: str, *, caller: str, clock: dt.datetime, text: str | None = None) -> dict:
    """A tool's write of a week's sessions: each one's round-trip read (``plan_session``) put
    back through ``put_sessions``; ``text`` (a whole week) for an edit."""
    with time_machine.travel(clock, tick=False), use_subject(SUBJECT), use_tool_caller(caller):
        if text is not None:
            return write_week(text, base_revision=None, reason="resubmit the week")
        with athlete_context(), open_session() as s:
            ids = list(s.execute(select(PlanSession.id).where(PlanSession.iso_week == iso_week)
                                 .order_by(PlanSession.ordinal)).scalars())
        reads = [plan_tools.plan_session(sid) for sid in ids]
        return plan_tools.put_sessions(
            items=[{"session_yaml": r["session_yaml"], "base_revision": r["base_revision"]} for r in reads],
            brief=current_brief(), reason="resubmit the week")


def test_an_unchanged_resubmission_after_an_anchor_change_changes_nothing_in_the_store(aid, anchors):
    """A new threshold pace re-reads the reps' minutes. The weekly's resubmission of next
    week and the daily's of this one, with Monday past, land as no change: no revision,
    Monday not refused. Next week's run takes the refreshed minutes quietly; Monday's keeps
    the minutes it was planned with (the record). The drift read sees nothing."""
    before = _state(aid)
    old = _stored(aid, NEXT_RUN)["estimated_duration_minutes"]
    monday = _stored(aid, MON_RUN)
    anchors.profile = dict(P2)

    weekly = _rewrite(NEXT_WEEK, caller="routine:weekly", clock=CLOCK)
    daily = _rewrite(THIS_WEEK, caller="routine:daily", clock=WEDNESDAY)

    assert weekly["changed"] is False and daily["changed"] is False
    assert _state(aid) == before
    refreshed = _stored(aid, NEXT_RUN)["estimated_duration_minutes"]
    assert refreshed == _expected_minutes(_distance_run(NEXT_RUN), P2) != old
    assert _stored(aid, MON_RUN) == monday
    assert monday["estimated_duration_minutes"] == _expected_minutes(_distance_run(MON_RUN, day="mon"), P1)
    assert _drift(aid, NEXT_WEEK).changed == []
    assert _drift(aid, THIS_WEEK).changed == []


def test_an_authored_structural_change_still_does_all_of_it_in_the_store(aid, anchors):
    """One more rep under the new anchor: the write cuts a revision, and the daily may not
    add it to a past Monday. The drift read shows the minutes it added."""
    anchors.profile = dict(P2)
    edit = _next_week(reps=4)
    before = _state(aid)
    landed = _rewrite(NEXT_WEEK, caller="routine:weekly", clock=LATER, text=edit)
    assert landed["changed"] is True
    revisions, rows = _state(aid)
    assert revisions > before[0] and rows[NEXT_RUN] == before[1][NEXT_RUN] + 1
    assert [d.session_id for d in _drift(aid, NEXT_WEEK).changed] == [NEXT_RUN]

    with pytest.raises(PastOrDoneRefused, match="a day before today"):
        _rewrite(THIS_WEEK, caller="routine:daily", clock=WEDNESDAY, text=_this_week(reps=4))


def test_a_session_a_new_anchor_makes_key_needs_no_decision_restated_in_the_store(anchors):
    """Seeded with no usable pace, the reps keep the easy label's word; a declared pace
    makes them hard, so the session is key (D1). The weekly's resubmission changes nothing:
    no revision, and the field and minutes stored."""
    anchors.profile = {}
    athlete = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_macro(MACRO_YAML, reason="seed the season")
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(_next_week(), reason="seed")
    assert _stored(athlete, NEXT_RUN)["effective_intensity"] == "easy"
    before = _state(athlete)

    anchors.profile = dict(P1)
    result = _rewrite(NEXT_WEEK, caller="routine:weekly", clock=CLOCK)
    assert result["changed"] is False and _state(athlete) == before
    stored = _stored(athlete, NEXT_RUN)
    assert stored["effective_intensity"] == "hard"
    assert stored["estimated_duration_minutes"] == _expected_minutes(_distance_run(NEXT_RUN), P1)
    assert _drift(athlete, NEXT_WEEK).changed == []


def test_the_same_holds_before_the_backfill_in_the_store(aid, anchors):
    """Rows with no field, the anchors unchanged: the weekly's and the daily's resubmissions
    (Monday past) change nothing. A session still to come takes the field quietly; Monday, the
    record, stays as it was stored, without one."""
    _strip_field(aid, [MON_RUN, THU_RIDE, NEXT_RUN, NEXT_RIDE])
    before = _state(aid)
    weekly = _rewrite(NEXT_WEEK, caller="routine:weekly", clock=CLOCK)
    daily = _rewrite(THIS_WEEK, caller="routine:daily", clock=WEDNESDAY)
    assert weekly["changed"] is False and daily["changed"] is False
    assert _state(aid) == before
    assert _stored(aid, NEXT_RUN)["effective_intensity"] == "hard"
    assert "effective_intensity" not in _stored(aid, MON_RUN)
    assert _stored(aid, THU_RIDE)["effective_intensity"] == "quality"
    assert _stored(aid, NEXT_RIDE)["effective_intensity"] == "quality"
    assert _drift(aid, NEXT_WEEK).changed == [] and _drift(aid, THIS_WEEK).changed == []


def test_before_the_backfill_an_authored_change_still_counts_in_the_store(aid, anchors):
    _strip_field(aid, [NEXT_RUN, NEXT_RIDE])
    edit = _next_week(reps=4)
    landed = _rewrite(NEXT_WEEK, caller="routine:weekly", clock=LATER, text=edit)
    assert landed["changed"] is True



# ── the record: a past or done session keeps its derived values ───────────────

MON, WED, FRI = "s_dvo0000021", "s_dvo0000022", "s_dvo0000023"


def test_a_past_or_done_session_keeps_its_derived_values_and_one_to_come_is_refreshed(anchors):
    """The record rule (``traen.coach.past_guard``). Seeded with no usable pace, three runs keep
    their typed minutes and the easy label's word. On Wednesday, with a pace declared and
    Wednesday's run already matched to an activity, the daily resubmits the week unchanged: no
    revision, nothing refused. Monday (past) and Wednesday (done) keep the minutes and the
    intensity they were planned with; Friday, still to come, takes the refreshed ones quietly."""
    anchors.profile = {}
    athlete = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_macro(MACRO_YAML, reason="seed the season")
        seed_week(week_text(_distance_run(MON, day="mon"), _distance_run(WED, day="wed"),
                            _distance_run(FRI, day="fri"), iso_week=THIS_WEEK), reason="seed")
    with use_athlete(athlete), open_session() as s:
        add_activity(s, dt.datetime(2026, 9, 23, 6, 0, tzinfo=UTC), minutes=55, key="7201",
                     raw_data={"activityId": "7201"})
    planned = {sid: _stored(athlete, sid) for sid in (MON, WED, FRI)}
    assert {sid: (g["estimated_duration_minutes"], g["effective_intensity"]) for sid, g in planned.items()} == {
        MON: (60, "easy"), WED: (60, "easy"), FRI: (60, "easy")}
    before = _state(athlete)

    anchors.profile = dict(P1)
    result = _rewrite(THIS_WEEK, caller="routine:daily", clock=WEDNESDAY)

    assert result["changed"] is False and _state(athlete) == before
    assert _stored(athlete, MON) == planned[MON]
    assert _stored(athlete, WED) == planned[WED]
    friday = _stored(athlete, FRI)
    assert friday["effective_intensity"] == "hard"
    assert friday["estimated_duration_minutes"] == _expected_minutes(_distance_run(FRI, day="fri"), P1) != 60


def test_a_revert_to_how_a_session_stands_refreshes_only_one_still_to_come(aid, anchors):
    """The same rule on the session revert: restoring each run's first revision, which is how both
    stand, under a new pace is no change. Monday (past) keeps its minutes; next week's run takes
    the refreshed ones."""
    monday, ahead = _stored(aid, MON_RUN), _stored(aid, NEXT_RUN)["estimated_duration_minutes"]
    before = _state(aid)
    anchors.profile = dict(P2)
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        past = plan_tools.plan_revert(session_id=MON_RUN, to_revision=1, reason="restore as planned")
        to_come = plan_tools.plan_revert(session_id=NEXT_RUN, to_revision=1, reason="restore as planned")
    assert past["changed"] is False and to_come["changed"] is False and _state(aid) == before
    assert _stored(aid, MON_RUN) == monday
    refreshed = _stored(aid, NEXT_RUN)["estimated_duration_minutes"]
    assert refreshed == _expected_minutes(_distance_run(NEXT_RUN), P2) != ahead
