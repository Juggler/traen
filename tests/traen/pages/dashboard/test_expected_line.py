"""The session view's "expected" line (session stimulus W2b, the doc's W2 item 4): a
secondary line on an upcoming session's work steps, never a target; its words written by
the server; none on a session already done.

It shows the RECORDED prediction (W2c; the W2b/W2c continuation): the prediction record on
the revision the athlete will execute, never a recomputation under today's anchors and
tables. A session with no record shows no expected values.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.analytics.prescription.builders import rep, rest, seg, session_dict, warmup, week_text
from tests.traen.plan_rows import parse_week_text
from traen.analytics.prediction.models import OwnHrUsed, PredictionRecord
from traen.analytics.prediction.record import not_predicted, predict
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.response import expected as E
from traen.analytics.response.models import BoutExpectation, ExpectedHr, ExpectedOutput, ExpectedRpe
from traen.pages.dashboard import plan_view as pv
from traen.schemas.dashboard import ExpectedStepView, StepView

METRICS = {"ftp": 250.0, "lthr_bike": 160.0, "threshold_speed": 4.0}
MONDAY = dt.date(2026, 7, 6)  # 2026-W28


def _bike():
    week = parse_week_text(week_text(session_dict(
        "bike", "endurance", warmup(), rep(2, seg(min_=20, pct=70, name="Steady"), rest(min_=5)),
        seg(min_=10, zone="Z2", of="lthr_bike", name="Easy spin"), sid="s_explinea01", day="tue",
    )))
    return week.sessions[0]


def _record(metrics: dict | None = None) -> PredictionRecord:
    """The record a write of ``_bike()`` would issue under ``metrics``, as stored and read."""
    record = predict(_bike(), AnchorSnapshot.from_values(metrics or METRICS, {}, read_on=MONDAY, build="test"))
    return PredictionRecord.model_validate(record.stored())


def _view(record: PredictionRecord | None, *, today: dt.date = MONDAY):
    return pv.build_session_view(MONDAY, _bike(), report=None, today=today, prediction=record)


def _work_steps(view):
    out = []
    for step in view.structure.steps:
        out.extend(step.children if step.kind == "group" else [step])
    return [s for s in out if s.kind == "work" and s.intent == "work"]


def test_an_upcoming_sessions_work_steps_carry_the_recorded_expected_line(monkeypatch):
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    record = _record()
    view = _view(record)
    steady, spin = _work_steps(view)
    assert steady.expected.hr == "HR 110–135 bpm from min 3"  # 134 widened over 20 min
    assert steady.expected.rpe == "RPE under 3"
    assert steady.expected.output is None  # the target is power: no power shown beside it
    assert steady.expected.label.startswith("Expected, not a target: heart rate 110 to 135 beats per minute")
    assert spin.expected.hr is None and spin.expected.output.startswith("≈ ") and spin.expected.output.endswith(" W")
    assert "about" in spin.expected.label and "watts" in spin.expected.label
    # The authored target is untouched beside it.
    assert steady.targets == ["70% ftp"]
    # Warm-ups, rests and groups carry none.
    assert view.structure.steps[0].expected is None


def _order(name: str) -> int:
    """The flattened order of the first bout named ``name``: what the record keys on."""
    from traen.enums import SportType
    from traen.transformers.plan_flattener import flatten_plan

    structure = _bike().prescription.model_dump()["session_structure"]
    return next(b.order for b in flatten_plan(SportType.BIKE, structure) if b.name == name)


def test_the_line_equals_the_records_values(monkeypatch):
    """Each value on the line is the record's, rendered: the expected HR of the bout's
    order, its expected RPE group and its expected output group."""
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    record = _record()
    steady, spin = _work_steps(_view(record))
    first, last = _order("Steady"), _order("Easy spin")
    (hr,) = [e.hr for e in record.expected_hr if first in e.orders]
    (rpe,) = [g for g in record.expected_rpe if first in g.orders]
    (out,) = [g.output for g in record.expected_output if last in g.orders]
    spin_rpe = next((g for g in record.expected_rpe if last in g.orders), None)
    assert steady.expected == pv.expected_step_view(
        BoutExpectation(hr=hr, rpe=ExpectedRpe(label=rpe.label, low=rpe.low, high=rpe.high))
    )
    assert spin.expected == pv.expected_step_view(
        BoutExpectation(output=out, rpe=None if spin_rpe is None else ExpectedRpe(
            label=spin_rpe.label, low=spin_rpe.low, high=spin_rpe.high))
    )


def test_the_line_is_unchanged_after_a_later_anchor_or_table_change(monkeypatch):
    """A changed FTP or LTHR, or a changed table (here the enabled cells), moves nothing:
    the view reads only the record."""
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    record = _record()
    before = _view(record)
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset())
    after_table = _view(record)
    assert after_table == before
    # What today's anchors and tables would predict differs; the view does not show it.
    recomputed = _view(_record({"ftp": 300.0, "lthr_bike": 175.0, "threshold_speed": 4.0}))
    assert recomputed != before
    assert _view(record) == before


def test_the_expected_line_sits_beside_the_absolute_target_and_never_replaces_it(monkeypatch):
    """Where main's m003 (#460) meets W2b/W2c: a step's absolute target resolves from the
    snapshot's threshold read, the expected line from the record, each in its own field.
    Passing the threshold read changes no expected value, a later anchor moves the target
    but not the recorded line, and a past session keeps its target and shows no line."""
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    record = _record()

    def view(metrics, today=MONDAY):
        return pv.build_session_view(MONDAY, _bike(), report=None, today=today,
                                     prediction=record, metrics=metrics, zone_sets={})

    lines = [s.expected for s in _work_steps(_view(record))]
    now = _work_steps(view(METRICS))
    assert [s.expected for s in now] == lines and lines[0] is not None
    assert (now[0].intensity_target.value, now[0].intensity_target.unit) == ("175", "W")  # 70 % of 250
    assert now[0].intensity_target.threshold == "FTP 250 W"
    later = _work_steps(view({**METRICS, "ftp": 300.0}))
    assert later[0].intensity_target.value == "210"
    assert [s.expected for s in later] == lines
    past = _work_steps(view(METRICS, today=MONDAY + dt.timedelta(days=3)))
    assert all(s.expected is None for s in past)
    assert past[0].intensity_target.value == "175"


def test_a_session_with_no_record_shows_no_expected_values():
    assert all(s.expected is None for s in _work_steps(_view(None)))
    unpredicted = PredictionRecord.model_validate(not_predicted("written before prediction records existed").stored())
    assert all(s.expected is None for s in _work_steps(_view(unpredicted)))


def test_a_session_already_past_carries_no_expected_line():
    view = _view(_record(), today=MONDAY + dt.timedelta(days=3))
    assert view.status == "missed"
    assert all(s.expected is None for s in _work_steps(view))


@pytest.mark.parametrize(
    ("expectation", "shown"),
    [
        (BoutExpectation(output=ExpectedOutput(metric="pace", of="threshold_speed", low=3.52, high=4.12, source="rpe")),
         {"output": "≈ 4:03–4:44 /km"}),
        (BoutExpectation(output=ExpectedOutput(metric="pace", of="css", low=1.0, high=None, source="rpe")),
         {"output": "≈ quicker than 1:40 /100m"}),
        (BoutExpectation(rpe=ExpectedRpe(label="vo2max", low=6.0, high=None)), {"rpe": "RPE 6+"}),
        (BoutExpectation(rpe=ExpectedRpe(label="threshold", low=4.0, high=5.0)), {"rpe": "RPE 4–5"}),
        (BoutExpectation(hr=ExpectedHr(zone="Z1", low_bpm=None, high_bpm=110, drift_high_bpm=112, lthr_bpm=160,
                                       basis="coggan_fthr", seconds=1800)),
         {"hr": "HR under 112 bpm from min 3"}),
    ],
)
def test_the_lines_words(expectation, shown):
    view = pv.expected_step_view(expectation)
    for field, text in shown.items():
        assert getattr(view, field) == text
    assert view.label.startswith("Expected, not a target: ")


@pytest.mark.parametrize(("spans", "shown"), [
    ([(121, 138), (123, 140), (125, 144)], "HR 121–138 bpm, 125–144 by rep 3, if ridden indoors"),
    ([(121, 138), (123, 140), None], "HR 121–138 bpm, 123–140 by rep 2, if ridden indoors"),
    ([(121, 138), None], "HR 121–138 bpm in rep 1, if ridden indoors"),
    ([(121, 138), (121, 138)], "HR 121–138 bpm, if ridden indoors"),
    ([(121, 138)], "HR 121–138 bpm if ridden indoors"),
])
def test_a_set_says_how_the_athletes_own_range_climbs(spans, shown):
    """A repeat is shown once, and its last repetition is expected higher than its first: the line says both, and
    where the range stops (the code review's finding, 2026-12-23)."""
    reps = [None if span is None else ExpectedHr(
        zone="Z2", low_bpm=span[0], high_bpm=span[1], drift_high_bpm=span[1], lthr_bpm=160, basis="own_rides_indoors",
        seconds=1200) for span in spans]
    own = OwnHrUsed(fitted_for=MONDAY, rides=20, judged=17, held=15)
    view = pv.expected_step_view(BoutExpectation(hr=reps[0]), reps, own)
    assert view.hr == shown
    assert "heart rate 121 to 138 beats per minute" in view.label and view.label.endswith("if ridden indoors")
    assert "held 15 of 17" in view.note


def test_the_schema_carries_it_and_refuses_strangers():
    line = ExpectedStepView(rpe="RPE 4–5", label="Expected, not a target: RPE 4 to 5", note="n")
    step = StepView(kind="work", name="x", expected=line)
    assert step.model_dump()["expected"]["rpe"] == "RPE 4–5"
    with pytest.raises(ValueError, match="target"):
        ExpectedStepView(rpe="RPE 4–5", label="x", note="n", target="nope")
    assert pv.expected_step_view(None) is None
