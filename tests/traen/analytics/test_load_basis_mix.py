"""The per-basis load breakdown `training_load` and `week_review` report, and
the `activity_detail` note (audit §2.4).

The pure helper is exercised on stand-ins; the two reads are exercised on
seeded rows so the payloads the tools return are the ones asserted on.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.analytics.activity_view import activity_detail_view
from traen.analytics.activity_view import load_basis_note as detail_note
from traen.analytics.load import get_load_history
from traen.analytics.load_basis import LoadBasisShare, load_basis_mix, load_basis_note
from traen.analytics.week import get_week_summary
from traen.db.models import ActivityResult
from traen.db.session import open_session, session_scope
from traen.enums import LOAD_BASIS_NOT_DERIVED, LoadBasis, SportType

# ── the pure helper ──────────────────────────────────────────────────────────


def _row(load, basis):
    return SimpleNamespace(load_score=load, load_basis=basis)


def test_mix_is_tss_weighted_with_session_counts_and_files_null_as_not_derived():
    mix = load_basis_mix(
        [
            _row(60.0, LoadBasis.HR),
            _row(30.0, LoadBasis.HR),
            _row(40.0, LoadBasis.DURATION),
            _row(20.0, None),
            _row(None, None),  # no load at all: nothing to attribute
        ]
    )
    assert mix == [
        LoadBasisShare(basis="hr", sessions=2, load_score=90.0, load_share=0.6),
        LoadBasisShare(basis="duration", sessions=1, load_score=40.0, load_share=0.267),
        LoadBasisShare(basis=LOAD_BASIS_NOT_DERIVED, sessions=1, load_score=20.0, load_share=0.133),
    ]


def test_mix_with_no_load_is_empty_and_zero_load_has_no_share():
    assert load_basis_mix([]) == []
    assert load_basis_mix([_row(None, None)]) == []
    (only,) = load_basis_mix([_row(0.0, LoadBasis.POWER)])
    assert only.load_share is None and only.sessions == 1


def test_note_names_the_fallback_the_plan_estimate_and_the_underived_share():
    note = load_basis_note(
        load_basis_mix(
            [
                _row(60.0, LoadBasis.POWER),
                _row(30.0, LoadBasis.DURATION),
                _row(10.0, None),
                _row(20.0, LoadBasis.PLANNED),
            ]
        )
    )
    assert note is not None
    assert "25 % of the load (1 session) is on the duration basis" in note
    assert "every swim" in note and "nothing measured" in note
    assert "not a measured intensity" in note
    assert "17 % of the load (1 session) is the linked planned session's estimate" in note
    assert "8 % of the load (1 session) has no load basis" in note
    assert "retransform pending" in note


def test_note_is_silent_when_every_load_is_measured_or_deliberately_reported():
    mix = load_basis_mix([_row(60.0, LoadBasis.POWER), _row(30.0, LoadBasis.CSS), _row(25.0, LoadBasis.RPE)])
    assert load_basis_note(mix) is None
    assert load_basis_note([]) is None


# ── the anchorless line (audit §2.5) ─────────────────────────────────────────


def test_anchorless_note_names_only_the_windows_sports_that_have_no_anchor():
    from traen.analytics.load_basis import anchorless_note

    assert anchorless_note(["run"], {"run", "swim"}) == (
        "no usable run anchors today — load is duration-based; see thresholds()"
    )
    assert anchorless_note(["swim", "bike", "strength"], {"bike", "run", "swim"}) == (
        "no usable bike anchors today — load is duration-based; see thresholds(); "
        "no usable swim anchors today — a swim has no class and a pace target has no pace "
        "(a swim's load needs no CSS); see thresholds()"
    )
    assert anchorless_note(["run", "swim", "bike"], {"bike", "run", "swim"}) == (
        "no usable bike or run anchors today — load is duration-based; see thresholds(); "
        "no usable swim anchors today — a swim has no class and a pace target has no pace "
        "(a swim's load needs no CSS); see thresholds()"
    )
    # A swim without a CSS loses no load: its line claims none.
    assert "duration-based" not in anchorless_note(["swim"], {"swim"})
    # The state is a snapshot at one date, so a closed week dates its own line:
    # the transform costs each row against the anchors of that row's own day.
    assert anchorless_note(["run"], {"run"}, when="as of 2026-08-30") == (
        "no usable run anchors as of 2026-08-30 — load is duration-based; see thresholds()"
    )
    # A run or ride anchored by its output alone loses the class of a summary-only session
    # (29b's Should 3): the window's such sports, after the anchorless ones.
    assert anchorless_note(["run", "bike", "swim"], {"swim"}, no_lthr={"bike", "run"}) == (
        "no usable swim anchors today — a swim has no class and a pace target has no pace "
        "(a swim's load needs no CSS); see thresholds(); "
        "no bike or run LTHR today — a bike or run with only a summary (data_tier partial) is unclassified; "
        "see thresholds()"
    )
    assert anchorless_note(["swim"], set(), no_lthr={"run"}) is None
    # Anchored sports, sports with no anchor concept, and an empty window say nothing.
    assert anchorless_note(["run"], {"bike"}) is None
    assert anchorless_note(["strength", "other"], {"bike", "run", "swim"}) is None
    assert anchorless_note([], {"bike", "run", "swim"}) is None


def test_the_basis_note_and_the_anchorless_note_read_as_one_sentence():
    from traen.analytics.load_basis import anchorless_note, load_notes_paragraph

    basis = load_basis_note(load_basis_mix([_row(30.0, LoadBasis.DURATION)]))
    anchors = anchorless_note(["run"], {"run"})
    assert load_notes_paragraph(basis, anchors) == f"{basis}; {anchors}"
    assert load_notes_paragraph(None, anchors) == anchors
    assert load_notes_paragraph(basis, None) == basis
    assert load_notes_paragraph(None, None) is None


def test_the_provisional_anchor_note_says_the_load_rests_on_an_estimate():
    """Once the estimate fires the sport is no longer anchorless, so the
    anchorless line goes away — this is the line that must take its place."""
    from traen.analytics.load_basis import provisional_anchor_note

    assert provisional_anchor_note(["run"], {"run"}) == (
        "run load and classification rest on a PROVISIONAL LTHR (estimated from ordinary "
        "sessions, low confidence — not a training target); see thresholds()"
    )
    assert provisional_anchor_note(["run", "bike", "strength"], {"bike", "run"}) == (
        "bike and run load and classification rest on a PROVISIONAL LTHR (estimated from ordinary "
        "sessions, low confidence — not a training target); see thresholds()"
    )
    # Sports outside the window, and a window with nothing provisional, say nothing.
    assert provisional_anchor_note(["run"], {"bike"}) is None
    assert provisional_anchor_note(["run"], set()) is None
    assert provisional_anchor_note([], {"run"}) is None


def test_all_three_notes_read_as_one_paragraph():
    """A triathlete mid-migration: part of the load on the duration fallback,
    the swim with no anchor at all, the run on the estimate."""
    from traen.analytics.load_basis import anchorless_note, load_notes_paragraph, provisional_anchor_note

    basis = load_basis_note(load_basis_mix([_row(30.0, LoadBasis.DURATION)]))
    paragraph = load_notes_paragraph(
        basis,
        anchorless_note(["run", "swim"], {"swim"}),
        provisional_anchor_note(["run", "swim"], {"run"}),
    )
    assert paragraph is not None
    assert paragraph.startswith(basis)
    assert "; no usable swim anchors today" in paragraph
    assert "; run load and classification rest on a PROVISIONAL LTHR" in paragraph


# ── the reads ────────────────────────────────────────────────────────────────

WEEK = "2026-W24"
MONDAY = date(2026, 6, 8)


def _seed(
    session, *, day: int, load: float | None, basis: LoadBasis | None, raw_data: dict | None = None, **over
) -> ActivityResult:
    fields = dict(load_score=load, load_basis=basis, data_tier="full")
    fields.update(over)
    return add_activity(session, datetime(2026, 6, day, 9, 0, tzinfo=UTC), minutes=60, raw_data=raw_data,
                        sport=fields.pop("sport_type", SportType.RUN), processed=False, generated_by="test", **fields)


@pytest.fixture
def seeded_engine(engine):
    with session_scope(engine) as s:
        _seed(s, day=8, load=60.0, basis=LoadBasis.HR)
        _seed(s, day=9, load=40.0, basis=LoadBasis.DURATION)
        _seed(s, day=10, load=20.0, basis=None)
    return engine


def test_training_load_reports_the_mix_and_says_so_in_notes(seeded_engine):
    with session_scope(seeded_engine) as s:
        result = get_load_history(s, granularity="week", periods=2, end_date=MONDAY.replace(day=14))
    assert result is not None
    payload = result.agent_view()
    assert payload["load_basis_mix"] == [
        {"basis": "hr", "sessions": 1, "load_score": 60.0, "load_share": 0.5},
        {"basis": "duration", "sessions": 1, "load_score": 40.0, "load_share": 0.333},
        {"basis": "not_derived", "sessions": 1, "load_score": 20.0, "load_share": 0.167},
    ]
    assert "load_basis_mix" in payload["definitions"]
    (note,) = [n for n in payload["notes"] if "duration basis" in n]
    assert "33 % of the load (1 session) is on the duration basis" in note
    assert "17 % of the load (1 session) has no load basis" in note and "retransform pending" in note


def test_week_review_totals_carry_the_mix_and_the_note(seeded_engine):
    with session_scope(seeded_engine) as s:
        summary = get_week_summary(s, WEEK)
    totals = summary.review_view(keys={}, today=date.today(), report=None)["totals"]
    assert totals["total_load"] == 120.0
    assert [share["basis"] for share in totals["load_basis_mix"]] == ["hr", "duration", "not_derived"]
    assert totals["load_basis_mix"][1] == {"basis": "duration", "sessions": 1, "load_score": 40.0, "load_share": 0.333}
    assert "duration basis" in totals["load_basis_note"] and "retransform pending" in totals["load_basis_note"]


def test_week_review_omits_the_note_when_every_load_is_measured():
    with open_session() as s:
        _seed(s, day=8, load=60.0, basis=LoadBasis.HR)
        _seed(s, day=9, load=80.0, basis=LoadBasis.POWER, sport_type=SportType.BIKE)
        summary = get_week_summary(s, WEEK)
    totals = summary.review_view(keys={}, today=date.today(), report=None)["totals"]
    assert "load_basis_note" not in totals
    assert totals["load_basis_mix"][0]["basis"] == "power"


# ── activity_detail ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "fields, expected",
    [
        (dict(load=50.0, basis=None), "not derived"),
        (dict(load=50.0, basis=LoadBasis.DURATION), "duration fallback"),
        (dict(load=50.0, basis=LoadBasis.PACE, avg_grade_adjusted_speed_ms=3.2), "grade-adjusted speed"),
        (dict(load=50.0, basis=LoadBasis.PACE), None),
        (dict(load=50.0, basis=LoadBasis.HR, avg_grade_adjusted_speed_ms=3.2), None),
        (dict(load=50.0, basis=LoadBasis.DURATION, sport_type=SportType.SWIM),
         "60 min counted: the full clock, pauses included"),
        (dict(load=50.0, basis=LoadBasis.DURATION, sport_type=SportType.SWIM, data_tier="manual",
              raw_data={"swim_report": {"text": "10x100", "fill_version": 1}}), "rests and pauses included"),
        # A row still stored on the retired pace rule says so until it is re-derived.
        (dict(load=50.0, basis=LoadBasis.CSS, sport_type=SportType.SWIM), "retransform pending"),
        (dict(load=None, basis=None), None),  # no load: nothing to explain
    ],
)
def test_activity_detail_note_is_derived_from_stored_columns(fields, expected):
    with open_session() as s:
        activity = _seed(s, day=8, **fields)
        note = detail_note(activity)
        detail = activity_detail_view(activity, s)
    if expected is None:
        assert note is None and detail["load_basis_note"] is None
    else:
        assert note is not None and expected in note
        assert detail["load_basis_note"] == note
    basis = fields["basis"]
    assert detail["load_basis"] == (basis.value if basis else None)


def _swim_row(load: float, basis: LoadBasis = LoadBasis.DURATION, *, minutes: int = 60, tier: str = "partial"):
    return ActivityResult(
        sport_type=SportType.SWIM, load_score=load, load_basis=basis, duration_minutes=minutes, data_tier=tier,
    )


@pytest.mark.parametrize("row", [
    _swim_row(37.3),  # below the rule on its own minutes
    _swim_row(30.0, minutes=40),
    _swim_row(50.0, LoadBasis.RPE, tier="manual"),
    _swim_row(50.0, LoadBasis.PLANNED, tier="manual"),
    _swim_row(50.0, LoadBasis.EXPLICIT, tier="manual"),
    _swim_row(50.0, LoadBasis.HR),
    _swim_row(50.0, LoadBasis.CSS),
], ids=["old rate", "old rate 40", "rpe", "planned", "explicit", "hr", "css"])
def test_a_swim_not_yet_rederived_is_never_called_flat_fifty(row):
    note = detail_note(row)
    assert "retransform pending" in note
    assert "counted" not in note


@pytest.mark.parametrize("load, minutes, counted", [
    (62.5, 40, "75 min"),  # 40 of timer, 75 of clock
    (65.0, 6, "78 min"),
    (37.1, 45, "45 min"),  # 44.5 min, which the column rounds up
])
def test_a_recorded_swims_note_names_the_minutes_counted(load, minutes, counted):
    note = detail_note(_swim_row(load, minutes=minutes))
    assert f"{counted} counted: the full clock, pauses included" in note
    assert "retransform pending" not in note


def test_a_logged_swims_note_names_no_clock():
    note = detail_note(_swim_row(50.0, tier="manual"))
    assert "60 min counted" in note and "rests and pauses included" in note
    assert "elapsed" not in note and "clock" not in note


def test_the_basis_definition_holds_for_a_swim_not_yet_rederived():
    from traen.analytics.load_basis import LOAD_BASIS_DEFINITION

    assert "never a swim's" not in LOAD_BASIS_DEFINITION
    assert "a swim's only until it is retransformed" in LOAD_BASIS_DEFINITION


def test_every_basis_a_ride_or_run_can_carry_is_defined_where_the_mix_is_served():
    """``power_curve`` (D311) once printed in the overview with no meaning beside it."""
    import inspect

    from traen.analytics.load_basis import LOAD_BASIS_DEFINITION
    from traen.analytics.overview import sections_context

    overview = inspect.getsource(sections_context).split("STORED scoring", 1)[1].split("FIXED yardstick", 1)[0]
    for basis in LoadBasis:
        assert basis.value in LOAD_BASIS_DEFINITION, basis
        if basis is not LoadBasis.EXPLICIT:  # a stated load, on hand logs only
            assert basis.value in overview, basis
