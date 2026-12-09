"""The running spike is reached for exactly the inputs it always was (WP30 step 6, trap 1).

``LONG_RUN_SPIKE`` is raised inside the ramp's per-sport loop. Until WP30 step 6 that call
sat behind the week-over-week flag's gate (``if sport not in WOW_RAMP_WARN: continue``,
whose keys were run, bike and swim), so the gate only ever skipped strength and other, and
the spike call is ``if sport == "run"``. Removing the week-over-week flag and its gate must
leave the spike, its severity and its message exactly as they were for every week: with no
previous week, a previous week below the old band and one above it, thin history, no
reference, and beside the strength sessions and the ``other`` history the old gate skipped.
This file passed on the commit before the step and after it. WP44b (science pre-review R1
item 9) since made 1.10 to 2.00 one warning tier and replaced the 90-day fallback with an
info flag on a week with no run in the last 30 days; the "no reference" note stays.
"""

from __future__ import annotations

import pytest

from tests.traen.audit_yaml import endurance_session, strength_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.baselines import SportBaselines
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.forecast.models import SessionEstimate


def _week(iso: str, runs: list[float], *, extra: tuple[str, ...] = ()):
    sessions = [
        endurance_session(sport="run", day=day, minutes=minutes, workout_type="long", sid=f"s_spk{iso[-2:]}{i:05d}")
        for i, (day, minutes) in enumerate(zip(("tue", "thu", "sat"), runs))
    ]
    return parse_week_text(week_yaml(iso, [*sessions, *extra]))


def _base(sport: str = "run", *, avg: float = 240.0, d30: float | None = 100.0, d90: float | None = 100.0):
    return {sport: SportBaselines(
        sport=sport, weekly_avg_minutes_28d=avg, weekly_avg_load_28d=avg, longest_minutes_30d=d30,
        longest_minutes_90d=d90, weekly_minutes_52w=[],
    )}


def _ramp(week, *, prev=None, baselines=None):
    estimates = [(s, SessionEstimate(sport=s.sport, title=s.title, tss=50.0)) for s in week.sessions]
    section, flags = build_ramp_section(
        week=week, prev_week=prev or week_before(week), baselines=baselines or {}, estimates=estimates,
    )
    spikes = [(f.code, f.severity, f.message, f.session_ids) for f in flags if f.code == "LONG_RUN_SPIKE"]
    return spikes, [n for n in section.notes if "single-session spike" in n]


#: The week's one run, which every spike flag names (its id, ``_week``'s first).
_RUN = "s_spk2800000"


def _spike(planned: float, ratio: str, window: str, reference: float, detail: str, severity: str):
    return [(
        "LONG_RUN_SPIKE", severity,
        f"longest planned run {planned:.0f} min (AUTHORED sessions only — a standing commitment is never the "
        f"week's long run) is {ratio}x the longest run in the last {window} days ({reference:.0f} min), "
        f"by minutes{detail}",
        [_RUN],
    )]


_NOTE = (
    "run: no run in the last 90 days, so the single-session spike check has no reference — "
    "treat every planned run as a return."
)
_SOURCE = "(observational, recreational runners). Minutes are traen's proxy for it."
_SPIKE = (
    ". Frandsen 2025 measured recorded distance: runs >10-100 % above the 30-day longest had about 1.5-1.6x the "
    f"injury rate of runs within 10 % {_SOURCE}"
)
_SEVERE = (
    ": over 100 % above it. Frandsen 2025 measured recorded distance: runs over 100 % above the 30-day longest had "
    f"about 2.3x the injury rate of runs within 10 % {_SOURCE}"
)

#: planned longest run against a 100-minute longest of the last 30 days.
_RATIOS = [
    (110.0, []),
    (111.0, _spike(111, "1.11", "30", 100, _SPIKE, "warning")),
    (131.0, _spike(131, "1.31", "30", 100, _SPIKE, "warning")),
    (201.0, _spike(201, "2.01", "30", 100, _SEVERE, "warning")),
]

#: The previous week's states the old gate's week-over-week flag read: none stored, an
#: empty week, below the old 10 % run band, above it.
_PREVIOUS = {
    "no previous week": lambda planned: None,
    "an empty previous week": lambda planned: _week("2026-W27", []),
    "below the old band": lambda planned: _week("2026-W27", [planned / 1.05]),
    "above the old band": lambda planned: _week("2026-W27", [planned / 1.5]),
}


@pytest.mark.parametrize("prev", list(_PREVIOUS))
@pytest.mark.parametrize(("planned", "expected"), _RATIOS, ids=["1.10", "1.11", "1.31", "2.01"])
def test_the_spike_fires_for_the_same_ratios_whatever_the_week_over_week_state(planned, expected, prev):
    week = _week("2026-W28", [planned])
    assert _ramp(week, prev=_PREVIOUS[prev](planned), baselines=_base()) == (expected, [])


@pytest.mark.parametrize("prev", list(_PREVIOUS))
def test_the_spike_ignores_strength_and_other_beside_the_run(prev):
    """The sports the old gate skipped: strength sessions, however large, and an ``other``
    history (a 28-day average, so the loop reaches its row and the old gate) change nothing."""
    extra = (
        strength_session(day="wed", minutes=300, workout_type="lower", sid="s_spkextr001"),
        strength_session(day="fri", minutes=300, workout_type="full_body", sid="s_spkextr002"),
    )
    week = _week("2026-W28", [131.0], extra=extra)
    baselines = {
        **_base(), **_base("strength", avg=10.0, d30=5.0, d90=5.0), **_base("other", avg=60.0, d30=5.0, d90=5.0),
    }
    assert _ramp(week, prev=_PREVIOUS[prev](131.0), baselines=baselines) == (
        _spike(131, "1.31", "30", 100, _SPIKE, "warning"), [])
    section, _ = build_ramp_section(week=week, prev_week=week_before(week), baselines=baselines, estimates=[])
    assert [s.sport for s in section.sports] == ["run", "strength", "other"]  # every row reached


def test_only_runs_spike():
    """A bike or swim session far past its own longest raises nothing: the rule is the run's."""
    for sport, wt in (("bike", "endurance"), ("swim", "aerobic_endurance")):
        week = parse_week_text(week_yaml("2026-W28", [
            endurance_session(sport=sport, day="sat", minutes=400, workout_type=wt, sid="s_spkother01"),
        ]))
        assert _ramp(week, baselines=_base(sport, d30=50.0, d90=50.0)) == ([], [])


def test_no_run_in_the_last_30_days_is_an_info_whatever_the_90_days_hold():
    week = _week("2026-W28", [150.0])
    no_reference = [(
        "LONG_RUN_SPIKE", "info",
        "longest planned run 150 min (AUTHORED sessions only — a standing commitment is never the week's long "
        "run): no run on record in the last 30 days, so the single-session spike check has no reference.",
        [_RUN],
    )]
    assert _ramp(week, baselines=_base(d30=None, d90=100.0)) == (no_reference, [])
    assert _ramp(week, baselines=_base(d30=None, d90=None)) == (no_reference, [_NOTE])
    assert _ramp(week, baselines={}) == (no_reference, [_NOTE])


def test_thin_history_still_spikes():
    """Below the 28-day floor the week reads as a return from a break, and the spike still runs."""
    week = _week("2026-W28", [60.0])
    assert _ramp(week, baselines=_base(avg=20.0, d30=40.0, d90=40.0)) == (
        _spike(60, "1.50", "30", 40, _SPIKE, "warning"), [])


def test_a_week_with_no_planned_run_raises_nothing():
    week = parse_week_text(week_yaml("2026-W28", [
        endurance_session(sport="bike", day="sat", minutes=90, workout_type="endurance", sid="s_spknorun01"),
    ]))
    assert _ramp(week, prev=_week("2026-W27", [60.0]), baselines=_base(d30=None, d90=None)) == ([], [])
