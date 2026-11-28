"""The commitment models and the expansion — gap 22 §8.1.

Table-driven where the module docstring makes a claim, because a rule stated in a
docstring can be broken in the loop three lines below it (gap 9's finding).

Two things here are testing lessons paid for by earlier gaps rather than this one:
every overlap is exercised in BOTH list orders (gap 20: a single-order test cannot
distinguish order-independence from luck), and every numeric hazard is authored as
YAML rather than constructed in Python, because YAML is the path gap 20's NaN came
in through.
"""

from __future__ import annotations

import datetime as dt

import pytest
import yaml
from pydantic import ValidationError

from traen.plan.commitments import (
    CommitmentOccurrence,
    CommitmentSkip,
    LocalTimeWindow,
    MatchRule,
    StandingCommitment,
    briefing_line,
    expand_occurrences,
)

# 2026-08-10 is a Monday.
_MON = dt.date(2026, 8, 10)
_FRI = dt.date(2026, 8, 14)
_SUN = dt.date(2026, 8, 16)


def _commitment(**kw) -> StandingCommitment:
    base = {
        "id": "c_00000000aa",
        "label": "Bike commute",
        "sport": "bike",
        "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
        "expected": {"duration_minutes": 30.0, "distance_km": 13.0, "intensity_zone": 1,
                     "estimated_load": 17.0},
        "load_basis": "device",
        "consumes_availability": False,
        "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45,
                       "distance_km_min": 10, "distance_km_max": 18},
    }
    base.update(kw)
    return StandingCommitment.model_validate(base)


def _expand(commitments, start=_MON, end=_SUN, unavailable=None):
    return expand_occurrences(
        commitments, start=start, end=end,
        unavailable_sports_by_day=unavailable or {},
    )


# ── expansion basics ─────────────────────────────────────────────────────────


def test_a_two_leg_weekday_commute_expands_to_ten_occurrences_in_a_week():
    got = _expand([_commitment()])
    assert len(got) == 10
    assert {o.day for o in got} == {_MON + dt.timedelta(days=i) for i in range(5)}
    assert sorted({o.ordinal for o in got}) == [1, 2]


def test_ordinal_is_not_a_clock_position_and_both_legs_are_identical():
    first, second = _expand([_commitment()])[:2]
    assert (first.ordinal, second.ordinal) == (1, 2)
    assert first.duration_minutes == second.duration_minutes == 30.0
    assert first.day == second.day


def test_expansion_is_ordered_by_day_then_id_then_ordinal_whatever_the_input_order():
    a = _commitment(id="c_00000000aa", label="A")
    b = _commitment(id="c_00000000bb", label="B", recurrence={"days": ["mon"]})
    forwards = _expand([a, b], end=_MON)
    backwards = _expand([b, a], end=_MON)
    assert [(o.commitment_id, o.ordinal) for o in forwards] == [
        (o.commitment_id, o.ordinal) for o in backwards
    ]
    assert [o.commitment_id for o in forwards] == ["c_00000000aa", "c_00000000aa", "c_00000000bb"]


# ── active_from / active_to ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("active_from", "active_to", "expected_days"),
    [
        (dt.date(2026, 1, 1), None, 5),                       # still standing
        (dt.date(2026, 8, 12), None, 3),                       # starts mid-week (Wed)
        (dt.date(2026, 1, 1), dt.date(2026, 8, 12), 3),        # ends Wed, inclusive
        (dt.date(2026, 1, 1), dt.date(2026, 8, 9), 0),         # ended before the week
        (dt.date(2026, 8, 17), None, 0),                       # starts after the week
    ],
)
def test_active_span_bounds_are_inclusive_at_both_ends(active_from, active_to, expected_days):
    got = _expand([_commitment(active_from=active_from, active_to=active_to)])
    assert len({o.day for o in got}) == expected_days


# ── skips ────────────────────────────────────────────────────────────────────


def test_a_skip_span_suppresses_every_day_it_covers_inclusively():
    c = _commitment(recurrence={
        "days": ["mon", "tue", "wed", "thu", "fri"],
        "times_per_day": 2,
        "skips": [{"start_date": dt.date(2026, 8, 11), "end_date": dt.date(2026, 8, 13),
                   "reason": "summer holiday", "declared_at": "2026-07-01"}],
    })
    assert {o.day for o in _expand([c])} == {_MON, _FRI}


def test_overlapping_skips_suppress_identically_in_both_list_orders():
    holiday = {"start_date": dt.date(2026, 8, 11), "end_date": dt.date(2026, 8, 12),
               "reason": "holiday", "declared_at": "2026-07-01"}
    shop = {"start_date": dt.date(2026, 8, 12), "end_date": dt.date(2026, 8, 13),
            "reason": "bike in the shop", "declared_at": "2026-08-01"}
    days = []
    for order in ([holiday, shop], [shop, holiday]):
        c = _commitment(recurrence={"days": ["mon", "tue", "wed", "thu", "fri"],
                                    "times_per_day": 2, "skips": order})
        days.append({o.day for o in _expand([c])})
    assert days[0] == days[1] == {_MON, dt.date(2026, 8, 14)}


def test_a_single_day_skip_is_a_span_of_one():
    c = _commitment(recurrence={
        "days": ["mon", "tue"], "times_per_day": 1,
        "skips": [{"start_date": _MON, "end_date": _MON, "reason": "WFH"}],
    })
    assert {o.day for o in _expand([c])} == {dt.date(2026, 8, 11)}


def test_a_skip_must_be_ordered():
    with pytest.raises(ValidationError, match="end_date"):
        CommitmentSkip.model_validate(
            {"start_date": dt.date(2026, 8, 12), "end_date": dt.date(2026, 8, 10),
             "reason": "backwards"}
        )


def test_a_skip_reason_is_required():
    with pytest.raises(ValidationError):
        CommitmentSkip.model_validate({"start_date": _MON, "end_date": _MON, "reason": ""})


# ── suppression composes with gap 20, in ONE direction only (§2.2.2) ─────────


def test_an_unavailable_sport_window_suppresses_that_days_occurrences():
    got = _expand([_commitment()], unavailable={dt.date(2026, 8, 11): ["bike"]})
    assert dt.date(2026, 8, 11) not in {o.day for o in got}
    assert len(got) == 8


def test_an_unavailable_sport_for_a_DIFFERENT_sport_suppresses_nothing():
    got = _expand([_commitment()], unavailable={dt.date(2026, 8, 11): ["swim"]})
    assert len(got) == 10


def test_a_zero_hour_budget_is_NOT_a_suppression_signal():
    """Gap 20: "a closure does not zero the day's hours", and nothing there is
    inferred. The expander is never handed hours at all — it takes only the
    declared unavailable sports — which is what makes the wrong inference
    unrepresentable rather than merely unimplemented."""
    import inspect

    from traen.plan import commitments

    sig = inspect.signature(commitments.expand_occurrences)
    assert "unavailable_sports_by_day" in sig.parameters
    assert not any("hour" in p.lower() or "budget" in p.lower() for p in sig.parameters)


def test_the_expander_cannot_reach_the_availability_resolver():
    """§2.5.1 made structural: a third input to availability precedence is, in gap
    20's words, "the signal to stop", so the composition happens at the CALLER and
    these two pure modules never import each other.

    Checked against the parsed IMPORTS rather than the source text — the module
    docstring names `plan.availability` on purpose, to say why the import is
    absent, and a substring check cannot tell an explanation from a dependency.
    """
    import ast
    import pathlib

    src = (
        pathlib.Path(__file__).resolve().parents[3] / "traen" / "plan" / "commitments.py"
    ).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not any("availability" in m for m in imported), imported
    # And the purity the module claims, from the same parse.
    assert not any(
        m.split(".")[0] in {"sqlalchemy"} or m.startswith(("traen.db", "traen.analytics"))
        for m in imported
    ), imported


def test_unavailable_sports_by_day_has_no_default_so_forgetting_it_is_a_TypeError():
    with pytest.raises(TypeError):
        expand_occurrences([_commitment()], start=_MON, end=_SUN)  # type: ignore[call-arg]


# ── the year / ISO-week boundary (gap 7's lost three days) ───────────────────


def test_expansion_straddles_a_year_boundary_without_losing_a_day():
    """Gap 7's census lost three days of 2026-W01 to a `>= '2026-01-01'` filter.
    2025-12-29 (Mon) .. 2026-01-04 (Sun) IS ISO week 2026-W01 and starts in 2025."""
    c = _commitment(active_from=dt.date(2025, 1, 1),
                    recurrence={"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1})
    got = _expand([c], start=dt.date(2025, 12, 29), end=dt.date(2026, 1, 4))
    assert {o.day for o in got} == {
        dt.date(2025, 12, 29), dt.date(2025, 12, 30), dt.date(2025, 12, 31),
        dt.date(2026, 1, 1), dt.date(2026, 1, 2),
    }
    assert dt.date(2025, 12, 29).isocalendar()[:2] == (2026, 1)


def test_a_leap_day_expands_like_any_other_day():
    c = _commitment(active_from=dt.date(2024, 1, 1),
                    recurrence={"days": ["thu"], "times_per_day": 1})
    got = _expand([c], start=dt.date(2024, 2, 26), end=dt.date(2024, 3, 3))
    assert [o.day for o in got] == [dt.date(2024, 2, 29)]


# ── load_basis: the zero-load contract ───────────────────────────────────────


def test_a_none_basis_commitment_carries_no_load_on_any_occurrence():
    c = _commitment(load_basis="none", match_rule=None,
                    expected={"duration_minutes": 45.0})
    got = _expand([c])
    assert got and all(o.estimated_load is None for o in got)


def test_a_none_basis_commitment_may_not_declare_a_load():
    with pytest.raises(ValidationError, match="zero load"):
        _commitment(load_basis="none", match_rule=None,
                    expected={"duration_minutes": 45.0, "estimated_load": 30.0})


def test_a_device_basis_commitment_requires_a_match_rule():
    with pytest.raises(ValidationError, match="requires a match_rule"):
        _commitment(match_rule=None)


def test_a_none_basis_commitment_may_not_carry_a_match_rule():
    with pytest.raises(ValidationError, match="match nothing"):
        _commitment(load_basis="none", expected={"duration_minutes": 45.0})


# ── the numeric hazard, authored as YAML (gap 20's crash path) ───────────────


@pytest.mark.parametrize("literal", [".nan", ".inf", "-.inf", "-1"])
@pytest.mark.parametrize("field", ["duration_minutes", "distance_km", "estimated_load"])
def test_nan_infinity_and_negatives_are_refused_from_yaml(field, literal):
    doc = yaml.safe_load(
        "duration_minutes: 30.0\ndistance_km: 13.0\nestimated_load: 17.0\n"
        f"{field}: {literal}\n"
    )
    with pytest.raises(ValidationError):
        _commitment(expected=doc)


def test_a_declared_zero_stays_legal_because_it_says_something():
    c = _commitment(expected=yaml.safe_load(
        "duration_minutes: 30.0\ndistance_km: 0.0\nestimated_load: 0.0\n"))
    assert c.expected.estimated_load == 0.0


def test_times_per_day_must_be_at_least_one():
    with pytest.raises(ValidationError):
        _commitment(recurrence={"days": ["mon"], "times_per_day": 0})


# ── recurrence.days ──────────────────────────────────────────────────────────


def test_an_unknown_weekday_is_refused():
    with pytest.raises(ValidationError, match="unknown weekdays"):
        _commitment(recurrence={"days": ["monday"]})


def test_days_are_deduplicated_and_canonically_ordered():
    c = _commitment(recurrence={"days": ["fri", "mon", "mon"], "times_per_day": 1})
    assert c.recurrence.days == ["mon", "fri"]


def test_at_least_one_weekday_is_required():
    with pytest.raises(ValidationError):
        _commitment(recurrence={"days": []})


# ── active span ──────────────────────────────────────────────────────────────


def test_active_to_before_active_from_is_refused():
    with pytest.raises(ValidationError, match="active_to"):
        _commitment(active_from=dt.date(2026, 8, 1), active_to=dt.date(2026, 7, 1))


# ── the minutes / availability split ─────────────────────────────────────────


def test_each_occurrence_carries_its_commitments_declaration():
    outside = _commitment(id="c_00000000aa", consumes_availability=False)
    inside = _commitment(id="c_00000000bb", label="Club ride", consumes_availability=True,
                         recurrence={"days": ["wed"], "times_per_day": 1},
                         expected={"duration_minutes": 120.0, "estimated_load": 100.0})
    got = _expand([outside, inside])
    assert sum(o.duration_minutes for o in got) == 10 * 30.0 + 120.0
    assert sum(o.duration_minutes for o in got if o.consumes_availability) == 120.0


# ── an occurrence has NO verdict, ever (§2.6) ────────────────────────────────


def test_an_occurrence_model_has_no_status_field_of_any_kind():
    forbidden = {"status", "completed", "missed", "partial", "modified", "compliance",
                 "adherence", "executed"}
    assert not (set(CommitmentOccurrence.model_fields) & forbidden)


def test_an_occurrence_rejects_a_status_field_rather_than_ignoring_it():
    with pytest.raises(ValidationError):
        CommitmentOccurrence.model_validate({
            "label": "Bike commute", "sport": "bike", "day": _MON, "ordinal": 1,
            "duration_minutes": 30.0, "load_basis": "device",
            "consumes_availability": False, "status": "missed",
        })


# ── MatchRule ────────────────────────────────────────────────────────────────


def test_match_rule_bounds_must_be_ordered():
    with pytest.raises(ValidationError, match="duration_minutes_max"):
        MatchRule.model_validate({"duration_minutes_min": 45, "duration_minutes_max": 20})
    with pytest.raises(ValidationError, match="distance_km_max"):
        MatchRule.model_validate({"duration_minutes_min": 20, "duration_minutes_max": 45,
                                  "distance_km_min": 18, "distance_km_max": 10})


@pytest.mark.parametrize(
    ("start", "end", "when", "expected"),
    [
        ("07:00", "09:00", "08:30", True),
        ("07:00", "09:00", "09:00", True),      # inclusive
        ("07:00", "09:00", "09:01", False),
        ("22:00", "02:00", "23:30", True),      # wraps midnight — a night shift
        ("22:00", "02:00", "01:00", True),
        ("22:00", "02:00", "12:00", False),
    ],
)
def test_a_local_time_window_may_wrap_midnight(start, end, when, expected):
    w = LocalTimeWindow.model_validate({"start": start, "end": end})
    assert w.contains(dt.time.fromisoformat(when)) is expected


# ── the briefing line (§2.10) — strings, not just types (gap 2's lesson) ─────


def test_the_briefing_line_is_one_line_and_names_the_budget_side():
    line = briefing_line(_commitment(), realised="observed 7.4/wk against 10/wk declared")
    assert "\n" not in line
    assert "Bike commute" in line and "mon-fri" in line and "x 2/day" in line
    assert "26 km/day" in line and "~60 min/day" in line and "~34 TSS/day" in line
    assert "outside the training-time budget" in line
    assert "observed 7.4/wk" in line


@pytest.mark.parametrize("days,shown", [
    (["mon", "wed", "fri"], "mon,wed,fri"),
    (["tue", "wed", "thu"], "tue-thu"),
    (["mon", "tue", "thu", "fri"], "mon,tue,thu,fri"),
    (["sat", "sun"], "sat,sun"),
])
def test_the_briefing_line_shows_a_range_only_for_days_in_a_row(days, shown):
    """G-10: mon, wed and fri once rendered as "mon-fri", five days."""
    line = briefing_line(_commitment(recurrence={"days": days, "times_per_day": 1}))
    assert line.startswith(f"Bike commute · {shown} ·")


def test_the_briefing_line_never_renders_a_verdict_word():
    line = briefing_line(_commitment())
    assert not any(w in line.lower() for w in ("missed", "completed", "compliance", "partial"))


def test_a_none_basis_briefing_says_no_load_was_recorded_rather_than_zero():
    line = briefing_line(_commitment(load_basis="none", match_rule=None,
                                     expected={"duration_minutes": 720.0}))
    assert "no load recorded (no activity file)" in line
    assert "TSS" not in line
