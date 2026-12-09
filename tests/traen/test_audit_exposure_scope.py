"""Each audit section says WHICH exposures it counted (issue #268).

THE SYNTHETIC WEEK IS THE ISSUE'S OWN: one authored bike session, plus ten
standing-commitment occurrences that consume no availability — the two-leg
weekday commute whose alternative is the train, not training. In the captured
audit that produced this issue, that week reported **eleven** exposures in
`ramp.session_count` while the availability commitment minutes were **zero**,
and neither number said why. Coaches then read real time-budget warnings as
commute artefacts, and read `SPORT_GAP_LONG` as an athlete who had not been on a
bike for a week.

The arithmetic is unchanged and deliberately so — the issue's own note says
several proposed arithmetic changes were rejected. Gap 22 requires commitments on
BOTH sides of the ramp comparison (the executed baseline already contains every
commute ride), #259 requires the availability resolver to stay the total answer
to its own question, and `COMMITMENT_DRIFT` stays exactly where it was. What
these tests pin is that each section states its scope and that the combined totals
carry their halves. (The flags whose messages restated the scope, `SPORT_GAP_LONG`
and the rest, were never served by the published audit and left in WP30 step 6.)
(The availability section, whose `AVAILABILITY_EXCEEDED` named the authored minutes over
the athlete's declared hours, went with the season-plan budget in WP29 step 6c.)
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.models import ExposureScope
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.audit.recovery import build_recovery_section
from traen.analytics.audit.spacing import build_spacing_section
from traen.plan.commitments import CommitmentOccurrence

ISO = "2026-W37"
PREV_ISO = "2026-W36"
MON = dt.date(2026, 9, 7)


def _bike(day: str, sid: str, minutes: float = 65.0) -> str:
    return endurance_session(
        sport="bike", day=day, minutes=minutes, workout_type="endurance", sid=sid,
    )


#: One authored ride, Wednesday. Everything else on the week is the commute.
ONE_RIDE = parse_week_text(week_yaml(ISO, [_bike("wed", "s_exp0000001")]))
PREV_ONE_RIDE = parse_week_text(week_yaml(PREV_ISO, [_bike("wed", "s_exp0000002")]))


def _commute(day: dt.date, ordinal: int = 1, *, consumes: bool = False) -> CommitmentOccurrence:
    """One leg of the weekday bike commute — 31 min, no availability cost."""
    return CommitmentOccurrence(
        commitment_id="c_commute01",
        label="Bike commute",
        sport="bike",
        day=day,
        ordinal=ordinal,
        duration_minutes=31.0,
        estimated_load=12.0,
        load_basis="device",
        consumes_availability=consumes,
    )


def _ten_occurrences(*, consumes: bool = False) -> list[CommitmentOccurrence]:
    """Two legs a day, Monday to Friday: ten occurrences, 310 minutes."""
    return [
        _commute(MON + dt.timedelta(days=offset), ordinal=leg, consumes=consumes)
        for offset in range(5)
        for leg in (1, 2)
    ]


def _ramp(week=ONE_RIDE, prev=None, occurrences=(), prev_occurrences=()):
    return build_ramp_section(
        week=week, prev_week=prev or week_before(week), baselines={}, estimates=[],
        occurrences=occurrences, prev_occurrences=prev_occurrences,
    )


# ── the ramp: why eleven ─────────────────────────────────────────────────────


def test_the_ramp_totals_carry_the_two_halves_that_make_them_up():
    section, _ = _ramp(occurrences=_ten_occurrences())
    bike = next(s for s in section.sports if s.sport == "bike")

    # The totals are unchanged: total exposure, exactly as gap 22 requires.
    assert bike.session_count == 11
    assert bike.planned_minutes == pytest.approx(65.0 + 310.0)
    # ...and now they explain themselves.
    assert (bike.authored_session_count, bike.commitment_occurrence_count) == (1, 10)
    assert bike.authored_minutes == pytest.approx(65.0)
    assert bike.commitment_minutes == pytest.approx(310.0)
    assert bike.authored_minutes + bike.commitment_minutes == pytest.approx(bike.planned_minutes)
    assert section.total_authored_minutes + section.total_commitment_minutes == pytest.approx(
        section.total_planned_minutes
    )


def test_the_ramp_note_explains_the_total_and_the_row_says_none_reach_the_budget():
    """These minutes are exposure, and the row says they are charged nothing. The note
    stops at the split and the scope: the audit serves no budget for it to point at."""
    section, _ = _ramp(occurrences=_ten_occurrences())
    bike = next(s for s in section.sports if s.sport == "bike")

    assert bike.commitment_minutes_on_budget == 0.0
    (note,) = [n for n in section.notes if n.startswith("bike:")]
    assert "11 exposure(s) = 1 authored session(s) + 10 standing-commitment occurrence(s)" in note
    assert "375 min = 65 authored + 310 commitment" in note
    assert "availability budget" not in note


def test_a_budget_consuming_commitment_is_counted_on_the_budget_instead():
    """The other declaration — a club ride, say — and the row flips. The athlete's
    answer decides, never a default."""
    section, _ = _ramp(occurrences=_ten_occurrences(consumes=True))
    bike = next(s for s in section.sports if s.sport == "bike")

    assert bike.commitment_minutes_on_budget == pytest.approx(310.0)


def test_both_sides_of_the_week_over_week_band_keep_their_commitments():
    """Gap 22's rule, now visible in the row: drop them from one side and the
    band reports a step change on whichever week the commitment was declared in."""
    section, _ = _ramp(
        prev=PREV_ONE_RIDE,
        occurrences=_ten_occurrences(),
        prev_occurrences=_ten_occurrences(),
    )
    bike = next(s for s in section.sports if s.sport == "bike")

    assert bike.planned_minutes == pytest.approx(bike.prev_week_minutes)
    assert bike.prev_week_authored_minutes == pytest.approx(65.0)
    assert bike.prev_week_commitment_minutes == pytest.approx(310.0)


def test_a_previous_week_with_no_stored_session_has_no_per_sport_figures_either():
    """BH-87's rule held per sport, not just in total: a week nothing was planned in has its
    commutes alone, so against it the week read "bike ramps 1.2x" beside the section's own
    note that the previous week is unknown."""
    previous_commutes = [occ.model_copy(update={"day": occ.day - dt.timedelta(days=7)}) for occ in _ten_occurrences()]
    section, _ = _ramp(occurrences=_ten_occurrences(), prev_occurrences=previous_commutes)
    bike = next(s for s in section.sports if s.sport == "bike")

    assert section.prev_week_total_minutes is None
    assert any(n.startswith(f"{PREV_ISO} has no stored session") for n in section.notes)
    assert bike.prev_week_minutes is None
    assert (bike.prev_week_authored_minutes, bike.prev_week_commitment_minutes) == (None, None)


def test_a_previous_week_planned_without_the_sport_still_counts_its_commitments():
    """The boundary of the rule above (E-S147): a previous week that holds a stored session, a
    swim only, is a planned week. A week planned without a bike is known, not unknown, so the bike
    keeps its commutes as last week's minutes, beside this week's."""
    previous_commutes = [occ.model_copy(update={"day": occ.day - dt.timedelta(days=7)}) for occ in _ten_occurrences()]
    swim_only = parse_week_text(week_yaml(PREV_ISO, [
        endurance_session(sport="swim", day="tue", minutes=45, workout_type="aerobic_endurance", sid="s_exp0000009"),
    ]))
    section, _ = _ramp(prev=swim_only, occurrences=_ten_occurrences(), prev_occurrences=previous_commutes)
    bike = next(s for s in section.sports if s.sport == "bike")

    assert section.prev_week_total_minutes == pytest.approx(45.0 + 310.0)
    assert bike.prev_week_minutes == pytest.approx(310.0)
    assert (bike.prev_week_authored_minutes, bike.prev_week_commitment_minutes) == (0.0, pytest.approx(310.0))
    assert bike.planned_minutes == pytest.approx(375.0)


def test_the_ramp_states_its_scope_and_its_week_before_counts_the_commitments():
    """Total exposure beside total exposure: the 375 minutes this week (65 authored + 310
    commitment) beside a previous week holding one 30-minute ride."""
    section, flags = build_ramp_section(
        week=ONE_RIDE, prev_week=parse_week_text(week_yaml(PREV_ISO, [])),
        baselines={}, estimates=[],
        occurrences=_ten_occurrences(),
    )
    assert section.exposure_scope == "authored_and_commitments"
    assert flags == []

    banded, flags = _ramp(
        prev=parse_week_text(week_yaml(PREV_ISO, [_bike("wed", "s_exp0000003", minutes=30)])),
        occurrences=_ten_occurrences(),
    )
    bike = next(s for s in banded.sports if s.sport == "bike")
    assert (bike.planned_minutes, bike.prev_week_minutes) == (pytest.approx(375.0), pytest.approx(30.0))
    assert flags == []


# ── spacing: authored, and said so, with the context beside it ───────────────


def test_a_commitment_is_never_a_hard_session_and_never_enters_the_timeline():
    """Fabricating a structured workout out of a declaration is the move the
    issue forbids, and gap 22 makes it structural: nothing here is a session."""
    week = parse_week_text(week_yaml(ISO, [
        endurance_session(sport="run", day="tue", minutes=45, workout_type="hills",
                          sid="s_exp0000006", percent=100.0),
    ]))
    bare = build_spacing_section(week=week, prev_week=week_before(week))
    with_commitments = build_spacing_section(
        week=week, prev_week=week_before(week), occurrences=_ten_occurrences(),
    )

    assert [h.model_dump() for h in with_commitments.hard_sessions] == [
        h.model_dump() for h in bare.hard_sessions
    ]
    assert any("EXPOSURE SCOPE authored_only" in n for n in with_commitments.notes)


# ── recovery: a rest day from authored training is not a day off ─────────────


def test_recovery_counts_authored_rest_days_and_says_how_many_carry_a_commitment():
    section = build_recovery_section(
        week=ONE_RIDE, daily_tss={}, training_days=(), occurrences=_ten_occurrences(),
    )

    assert section.exposure_scope == "authored_only"
    # Six days carry no authored session; five of them carry the commute.
    assert section.rest_days == 6
    assert section.rest_days_with_commitments == 4  # Mon, Tue, Thu, Fri (Wed has the ride)
    assert any("EXPOSURE SCOPE authored_only" in n for n in section.notes)


# ── the scopes are a closed vocabulary, and every section declares one ───────


def test_every_section_declares_a_scope_from_the_one_vocabulary():
    from typing import get_args

    scopes = set(get_args(ExposureScope))
    ramp, _ = _ramp(occurrences=_ten_occurrences())
    spacing = build_spacing_section(week=ONE_RIDE, prev_week=week_before(ONE_RIDE))
    recovery = build_recovery_section(week=ONE_RIDE, daily_tss={}, training_days=())

    declared = {
        "ramp": ramp.exposure_scope,
        "spacing": spacing.exposure_scope,
        "recovery": recovery.exposure_scope,
        # The training days in a row reach back past the plan, into what was recorded (D223).
        "recovery's training days in a row": recovery.max_consecutive_training_days_scope,
    }
    assert set(declared.values()) == scopes
    assert declared == {
        "ramp": "authored_and_commitments",
        "spacing": "authored_only",
        "recovery": "authored_only",
        "recovery's training days in a row": "recorded_then_authored",
    }


def test_the_published_audit_labels_each_sections_scope():
    """The distinction has to be stated where the caller reads the numbers. Since the MCP
    pivot the published description is one paragraph (WP3b): it points the reader at
    `exposure_scope`, and every section the published audit serves carries its own label,
    so the payload names the scope of each number it holds."""
    from pydantic import BaseModel

    from traen.analytics.audit.models import WeekAudit
    from traen.app.mcp.toolspec import description_for
    from traen.app.tools import plan as plan_tools

    assert "exposure_scope" in description_for(plan_tools.plan_audit)
    sections = {
        name: field.annotation for name, field in WeekAudit.model_fields.items()
        if isinstance(field.annotation, type) and issubclass(field.annotation, BaseModel)
    }
    assert {name: model.model_fields["exposure_scope"].default for name, model in sections.items()} == {
        "ramp": "authored_and_commitments",
        "distribution": "authored_only",
        "prescription": "authored_only",
        "spacing": "authored_only",
        "recovery": "authored_only",
    }
