"""Honest estimates (the agent design's G5, card 14).

"Done when": the audit has no ACWR, the running spike check runs, and CTL, ATL,
TSB and FTP carry their labels. One section per clause here, but the spike's, which is
``test_audit_ramp.py``'s; the week before as context, never a ratio, is there too, and the
guard that keeps a ratio out of the code is ``harness/test_harness_audit_no_acwr.py``'s.
"""

from __future__ import annotations

import datetime as dt
from itertools import pairwise
from pathlib import Path
from typing import get_args

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.threshold_state.test_measurement_surfaces import _four_path_result
from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.baselines import SportBaselines
from traen.analytics.audit.models import FlagCode, SportRamp
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.estimate_labels import (
    ESTIMATE_LABELS,
    FTP_LABEL,
    TSB_BANDS,
    TSB_BANDS_NOTE,
    TSB_EDGES,
    tsb_band,
)
from traen.analytics.forecast.models import ForecastResult, SeedState
from traen.analytics.forecast.projection import assemble_forecast
from traen.analytics.load import LoadHistoryResult, get_load_history
from traen.analytics.threshold_state.view import agent_view
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType
from traen.plan.dates import session_date
from traen.timezone import use_athlete_zone

ROOT = Path(__file__).resolve().parents[2]


def _run_week(minutes: float, *, iso: str = "2026-W28", workout_type: str = "long"):
    return parse_week_text(week_yaml(iso, [
        endurance_session(sport="run", day="sat", minutes=minutes, workout_type=workout_type, sid="s_honest0001"),
    ]))


def _base(avg: float, *, longest_30d=None) -> dict[str, SportBaselines]:
    return {"run": SportBaselines(
        sport="run", weekly_avg_minutes_28d=avg, weekly_avg_load_28d=avg, longest_minutes_30d=longest_30d,
    )}


def _ramp(week, baselines):
    return build_ramp_section(
        week=week, prev_week=week_before(week), baselines=baselines, estimates=[],
    )


# ── the audit has no ACWR ────────────────────────────────────────────────────


def test_the_audit_vocabulary_and_ramp_carry_no_acute_chronic_ratio():
    assert not {c for c in get_args(FlagCode) if "CHRONIC" in c or "ACWR" in c}
    assert not {f for f in SportRamp.model_fields if "chronic" in f or "acwr" in f}


def test_a_week_far_above_the_28_day_average_draws_no_ratio_flag_and_keeps_the_average_as_context():
    """Planned 360 min on a 240 min/wk average used to read `1.5x` and warn."""
    section, flags = _ramp(_run_week(360, workout_type="easy"), _base(240.0, longest_30d=360.0))
    assert flags == []
    run = next(s for s in section.sports if s.sport == "run")
    assert run.baseline_weekly_minutes_28d == 240.0


# ── CTL, ATL, TSB and FTP carry their labels ─────────────────────────────────


def test_the_labels_say_description_and_anchor_not_measure_or_prediction():
    for key in ("ctl", "atl", "tsb"):
        assert "description" in ESTIMATE_LABELS[key] and "not" in ESTIMATE_LABELS[key]
    assert "not a prediction" in ESTIMATE_LABELS["ctl"]
    assert "training anchor" in FTP_LABEL and "not a measured threshold" in FTP_LABEL
    assert "lactate steady state" in ESTIMATE_LABELS["css"]


# ── The TSB bands on the Stats chart (E-S195) ────────────────────────────────


@pytest.mark.parametrize(("tsb", "band"), [
    (-30.1, "far_above"), (-30.0, "above"), (-30.04, "above"), (-10.1, "above"), (-10.0, "near"),
    (5.0, "near"), (5.1, "below"), (25.0, "below"), (25.1, "far_below"), (None, None),
])
def test_a_tsb_edge_belongs_to_the_band_nearer_zero_on_the_printed_value(tsb, band):
    assert tsb_band(tsb) == band


def test_the_key_names_the_edges_the_bands_are_cut_at():
    """The key's ranges are text and its ticks the edges: each edge splits two bands, and each range
    names the edges it sits between, as the chart prints them."""
    ranges = " ".join(span for _, span, _ in TSB_BANDS)
    for edge in TSB_EDGES:
        assert tsb_band(edge - 0.1) != tsb_band(edge + 0.1), edge
        assert f"{'+' if edge > 0 else '\u2212'}{abs(edge):.0f}" in ranges, edge
    inside = [TSB_EDGES[-1] + 1, *((hi + lo) / 2 for lo, hi in pairwise(reversed(TSB_EDGES))), TSB_EDGES[0] - 1]
    assert [key for key, _, _ in TSB_BANDS] == [tsb_band(point) for point in inside]  # top down


def test_a_tsb_band_is_absolute_points_never_a_share_of_ctl():
    """-20 is the same band at any CTL: a band on TSB over CTL is an acute:chronic ratio (E-S196)."""
    assert tsb_band(40.0 - 60.0) == tsb_band(120.0 - 140.0) == "above"


def test_the_tsb_bands_words_claim_nothing_the_load_model_cannot_carry():
    words = " ".join([TSB_BANDS_NOTE, *(f"{span} {said}" for _, span, said in TSB_BANDS)]).lower()
    for claim in ("fresh", "fatigue", "form", "risk", "optimal", "transition", "readiness", "detrain"):
        assert claim not in words, claim
    assert "not tested thresholds" in words


def test_the_agent_load_tools_print_no_tsb_band():
    """The bands are the dashboard's: a band beside the numbers would prime the athlete's Claude toward a
    verdict (E-A44), and the forecast carries numbers and no flags."""
    assert "band" not in ForecastResult.model_fields
    assert not [name for name in LoadHistoryResult.model_fields if "band" in name]


def _seed_bike(session, day: dt.date) -> None:
    add_activity(session, dt.datetime.combine(day, dt.time(12, 0), tzinfo=dt.timezone.utc), sport=SportType.BIKE,
                 minutes=60, load_score=60.0, load_basis=LoadBasis.EXPLICIT)


def test_training_load_labels_ctl_atl_and_tsb():
    end = dt.date(2026, 9, 5)
    with open_session() as s:
        for i in range(14):
            _seed_bike(s, end - dt.timedelta(days=i))
    with use_athlete_zone(dt.timezone.utc), open_session() as s:
        result = get_load_history(s, granularity="week", periods=2, end_date=end, sports=["bike"])
    for key in ("ctl", "atl", "tsb"):
        assert result.definitions[key] == ESTIMATE_LABELS[key]
    assert "prediction" in result.definitions["per_sport_state"]


def test_the_forecast_labels_its_load_model_and_the_ftp_it_used():
    assert {"ctl", "atl", "tsb"} <= set(ForecastResult(seed=SeedState(anchor_date=dt.date(2026, 6, 15))).labels)
    week = _run_week(60, iso="2026-W25", workout_type="easy")
    result = assemble_forecast(
        anchor_date=dt.date(2026, 6, 15), seed_ctl=50.0, seed_atl=50.0,
        profile={"ftp": 250.0, "threshold_speed": 4.0}, zone_sets={},
        sessions=[(session_date(week.iso_week, s.day), s) for s in week.sessions],
    )
    assert result.labels == {k: ESTIMATE_LABELS[k] for k in ("ctl", "atl", "tsb", "ftp")}


def test_the_threshold_read_labels_ftp_once():
    view = agent_view(_four_path_result())
    assert view["labels"] == {"ftp": FTP_LABEL}


@pytest.mark.parametrize("key", ["ctl", "atl", "tsb", "ftp", "css"])
def test_every_label_is_one_line_of_plain_text(key):
    assert "\n" not in ESTIMATE_LABELS[key] and len(ESTIMATE_LABELS[key]) < 260
