"""What a done session's screen draws of its recording (``recorded_parts``): its efforts in time order,
a planned effort not done in its place, and nothing where the recording has nothing to divide."""
from __future__ import annotations

import datetime as dt

import pytest

from tests.traen import session_analysis_fixtures as fx
from traen.analytics.session_analysis.subject import SessionSubject, load_subject, no_stream_coverage
from traen.analytics.streams import StreamRead
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, ActivitySplit, RawActivity
from traen.db.session import open_session
from traen.enums import SportType
from traen.pages.dashboard import recording_parts
from traen.pages.dashboard.recording_parts import recorded_parts
from traen.schemas.session_analysis import (
    Alignment,
    MissingStep,
    PrescribedTarget,
    ResolvedTarget,
    Segment,
    SessionStructure,
)
from traen.schemas.streams import StreamPayload


def _parts(athlete, key: str):
    with use_athlete(athlete), open_session() as session:
        return recorded_parts(load_subject(session, key))


def test_a_session_of_reps_is_its_warm_up_reps_and_cool_down_with_what_each_was_and_should_have_been():
    parts = _parts(fx.seed_five_by_five(), fx.KEY)
    assert [(p.id, p.kind) for p in parts] == [
        ("warmup", "before"), *((f"rep:{n}", "effort") for n in range(1, 6)), ("cooldown", "after")]
    rep = parts[1]
    assert (rep.start_s, rep.end_s, rep.duration_s) == (*fx.REPS[0], 300)
    assert rep.avg_power == round(fx.REP_W) and rep.avg_hr is not None
    assert (rep.target.channel, rep.target.duration_s) == ("power", 300)
    assert (rep.target.value, rep.outcome) == (fx.REP_W, "on_target")


def test_a_pool_swim_is_its_reps_alone_and_a_steady_run_has_no_parts():
    assert _parts(fx.seed_steady_run(), fx.STEADY_KEY) == []
    # The swim's fixture runs on for 22 minutes after its last length: no part of it.
    swim = _parts(fx.seed_pool_swim(), fx.SWIM_KEY)
    assert [p.kind for p in swim] == ["effort"] * fx.SWIM_REPS
    assert {p.duration_s for p in swim} == {fx.SWIM_LENGTHS_PER_REP * fx.SWIM_LENGTH_S}


# ── the rules, on a made-up segment map ─────────────────────────────────────


def _target(rep_index: int | None = None, *, duration_s: float | None = None, held: bool = False) -> PrescribedTarget:
    resolved = ResolvedTarget(kind="power", channel="power", basis="zone", low=190, high=210, anchor="ftp",
                              anchor_value=250) if held else None
    return PrescribedTarget(step_name="Step", intent="work", rep_index=rep_index, duration_s=duration_s,
                            resolution="resolved" if held else "no_target", resolved=resolved)


def _segment(segment_id: str, kind: str, start_s: int, end_s: int, target: PrescribedTarget | None = None) -> Segment:
    return Segment(id=segment_id, kind=kind, start_s=start_s, end_s=end_s, duration_s=end_s - start_s,
                   source="bout", target=target)


def _missing(rep_index: int) -> MissingStep:
    return MissingStep(outcome="missed", target=_target(rep_index))


def _drawn(monkeypatch, *segments: Segment, missing: tuple[MissingStep, ...] = (), basis: str = "comparator",
           recorded: bool = True, stream: StreamPayload | None = None):
    """``recorded_parts`` of an hour's ride the segment map divides so."""
    coverage = no_stream_coverage(None)
    subject = SessionSubject(
        activity=ActivityResult(sport_type=SportType.BIKE, duration_minutes=60),
        raw=RawActivity(provider="garmin", provider_activity_id="parts"), activity_key="parts",
        day=dt.date(2026, 10, 14), iso_week="2026-W42", coverage=coverage,
        stream=StreamRead(payload=stream, coverage=coverage) if stream else None,
        laps=[ActivitySplit(split_order=1)] if recorded else [], lengths=[], summary=None, entry=None, planned=None,
        session_revision=None, general_info={}, all_planned=[], adherence=None, adherence_failed=None, profile={},
        zone_sets={},
    )
    structure = SessionStructure(
        activity_key="parts", date="2026-10-14", sport="bike", total_s=3600,
        alignment=Alignment(basis=basis, applicable=True, anchors_as_of="2026-10-14"),
        segments=list(segments), missing=list(missing), coverage=coverage)
    monkeypatch.setattr(recording_parts, "build_structure", lambda _subject: structure)
    return recorded_parts(subject)


@pytest.mark.parametrize(("done", "missed", "order"), [
    ((1, 3), (2,), ["rep:1", "missing:2", "rep:3"]),
    ((2, 3), (1,), ["missing:1", "rep:2", "rep:3"]),
    ((1, 2), (3, 4), ["rep:1", "rep:2", "missing:3", "missing:4"]),
    ((), (1, 2), ["missing:1", "missing:2"]),
])
def test_an_effort_not_done_stands_where_the_plan_had_it_before_the_cool_down(monkeypatch, done, missed, order):
    reps = [_segment(f"rep:{n}", "rep", 600 * n, 600 * n + 300, _target(n)) for n in done]
    parts = _drawn(monkeypatch, _segment("warmup", "warmup", 0, 600), *reps,
                   _segment("cooldown", "cooldown", 3000, 3600), missing=tuple(_missing(n) for n in missed))
    assert [p.id for p in parts] == ["warmup", *order, "cooldown"]
    assert {p.outcome for p in parts if p.id.startswith("missing")} == {"missed"}


@pytest.mark.parametrize(("planned_s", "shown"), [(600, True), (460, True), (240, False), (None, False)])
def test_a_warm_up_shows_its_steps_target_only_where_the_step_covers_it(monkeypatch, planned_s, shown):
    """The map gives the whole stretch before the first effort the first warm-up step's target: a
    ten-minute ride out read as held to its first four minutes."""
    warmup, _rep = _drawn(monkeypatch, _segment("warmup", "warmup", 0, 600, _target(duration_s=planned_s, held=True)),
                          _segment("rep:1", "rep", 600, 900, _target(1)))
    assert (warmup.target is not None) is shown


@pytest.mark.parametrize(("held", "band"), [(True, (190, 210)), (False, (None, None))])
def test_a_session_planned_as_one_effort_is_one_part_whatever_was_detected_inside_it(monkeypatch, held, band):
    """Held to a band or to a feel: an easy hour planned by feel read as the two hills in it."""
    (whole,) = _drawn(monkeypatch, _segment("steady", "steady", 0, 3600, _target(1, held=held)),
                      _segment("work:1", "work", 900, 1200), _segment("work:2", "work", 1800, 2100))
    assert (whole.kind, (whole.target.low, whole.target.high)) == ("whole", band)


@pytest.mark.parametrize(("missing", "shown"), [(12, 150), (13, None)])
def test_a_part_shows_no_average_heart_rate_of_a_fifth_or_more_unread(monkeypatch, missing, shown):
    """Its last five minutes hold 60 bins of 5 s: the average of what is left is not the effort's (D309)."""
    stream = StreamPayload(step_s=5, channels={"hr": [130.0] * 660 + [None] * missing + [150.0] * (60 - missing)})
    parts = _drawn(monkeypatch, _segment("warmup", "warmup", 0, 3300), _segment("rep:1", "rep", 3300, 3600, _target(1)),
                   stream=stream)
    assert [p.avg_hr for p in parts] == [130, shown]


def test_a_recording_with_nothing_to_divide_has_no_parts(monkeypatch):
    long, short = _segment("work:1", "work", 100, 3500), _segment("work:1", "work", 1200, 2400)
    assert _drawn(monkeypatch, _segment("steady", "steady", 0, 3600)) == []
    assert _drawn(monkeypatch, long, basis="bouts_only") == []  # one effort that is nearly the whole
    assert [p.id for p in _drawn(monkeypatch, short, basis="bouts_only")] == ["work:1"]
    assert _drawn(monkeypatch, short, basis="laps") == []  # a lapped swim: its laps are listed as they are
    assert _drawn(monkeypatch, short, recorded=False) == []  # no stream, laps or lengths
