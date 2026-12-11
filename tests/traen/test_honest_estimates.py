"""Honest estimates (the agent design's G5, card 14).

"Done when": the audit has no ACWR, the running spike check runs, and CTL, ATL,
TSB and FTP carry their labels. One section per clause.
"""

from __future__ import annotations

import datetime as dt
from itertools import pairwise
from pathlib import Path
from typing import get_args

import pytest

from scripts.harness import domain_rules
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


def _ramp(week, baselines, prev_week=None):
    return build_ramp_section(
        week=week, prev_week=prev_week or week_before(week), baselines=baselines, estimates=[],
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


def test_week_to_week_change_is_descriptive_context_never_an_injury_predictor():
    prev = _run_week(300, iso="2026-W27", workout_type="easy")
    section, flags = _ramp(_run_week(360, workout_type="easy"), _base(300.0, longest_30d=400.0), prev_week=prev)
    assert flags == []
    run = next(s for s in section.sports if s.sport == "run")
    assert (run.planned_minutes, run.prev_week_minutes) == (360.0, 300.0)


def test_the_harness_check_passes_on_the_audit_and_fails_on_a_planted_ratio(tmp_path):
    assert domain_rules.check_audit_has_no_acwr().ok
    (tmp_path / "ramp.py").write_text(
        "def build(planned, base):\n"
        "    chronic_ratio = planned / base.weekly_avg_minutes_28d\n"
        "    return chronic_ratio\n",
        encoding="utf-8",
    )
    result = domain_rules.check_audit_has_no_acwr(tmp_path)
    assert not result.ok and "chronic_ratio" in result.detail
    (tmp_path / "ramp.py").write_text("from traen.analytics.load import compute_load_curve\n", encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr(tmp_path)
    assert not result.ok and "traen.analytics.load" in result.detail


AUDIT_ENTRY = "traen/coach/audit_read.py"


@pytest.mark.parametrize("plant, finding", [
    ("\nacwr = 1.3\n", "traen/coach/audit_read.py:"),
    ("\nfrom traen.analytics.load import seed_state\n", "traen/coach/audit_read.py:"),
    ("\nimport traen.analytics.load\n", "imports traen.analytics.load"),
    # the package-level and the relative from-import, and a ratio named by an async def (round 2's
    # survey, K-10)
    ("\nfrom traen.analytics import load\n", "imports traen.analytics.load"),
    ("\nfrom ..analytics import load\n", "imports traen.analytics.load"),
    ("\nasync def chronic_ramp_of(week):\n    return None\n", "chronic_ramp_of"),
])
def test_the_audits_db_entry_is_the_audits_code(scratch_tree, plant, finding):
    """The entry left `traen/analytics/audit/` for `traen/coach/` (code-quality piece 13): the
    guard follows it, by the assembler it calls, so a ratio or the load model there fails too."""
    assert domain_rules.check_audit_has_no_acwr().ok
    path = scratch_tree / AUDIT_ENTRY
    path.write_text(path.read_text(encoding="utf-8") + plant, encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and finding in result.detail, result.detail


@pytest.mark.parametrize("source", [
    "from traen.analytics.audit.dated import assemble_dated_audit\n",
    "from traen.analytics.audit import dated\n\nCALL = dated.assemble_dated_audit\n",
], ids=["by-name", "off-the-module"])
def test_any_module_calling_the_audits_assembler_is_held_to_the_rule(scratch_tree, source):
    (scratch_tree / "traen/pages/_probe_audit.py").write_text(
        "from traen.analytics.load import seed_state\n" + source, encoding="utf-8",
    )
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "traen/pages/_probe_audit.py:1: imports traen.analytics.load" in result.detail


DOSE_RENDERER = "traen/coach/dose.py"


@pytest.mark.parametrize("plant, finding", [
    # planned ÷ the 28-day average, the acute:chronic ratio (E-S35), however it is spelled
    ("\ndef _x(row):\n    return row.planned_minutes / row.baseline_weekly_minutes_28d\n",
     "divides row.planned_minutes by row.baseline_weekly_minutes_28d"),
    ("\ndef _x(row, v):\n    v /= row.weekly_avg_minutes_28d\n    return v\n",
     "divides v by row.weekly_avg_minutes_28d"),
    # a difference column turned back into a percentage (item 1b, D201; E-S193), by its dividend or its divisor
    ("\ndef _x(vs_avg_28d, avg):\n    return vs_avg_28d / avg\n", "divides vs_avg_28d by avg"),
    ("\ndef _x(diff, baseline_weekly_minutes_28d):\n    return diff * 100 / baseline_weekly_minutes_28d\n",
     "divides diff * 100 by baseline_weekly_minutes_28d"),
    ("\ndef _x(vs_prev_week, v):\n    vs_prev_week //= v\n    return vs_prev_week\n", "divides vs_prev_week by v"),
    # a week-over-week ratio, read off the audit or computed (E-S20)
    ("\ndef _x(row):\n    return row.wow_ratio\n", "wow_ratio"),
    ("\ndef _x(row):\n    return getattr(row, 'wow_ratio')\n", "wow_ratio"),
    ("\ndef _x(row):\n    return row.planned_minutes / row.prev_week_done_minutes\n",
     "divides row.planned_minutes by row.prev_week_done_minutes"),
    # and the audit's own rules
    ("\nacwr = 1.3\n", "traen/coach/dose.py:"),
])
def test_the_session_writes_dose_renderer_shows_no_ratio_against_a_baseline(scratch_tree, plant, finding):
    """The write's answer shows the audit's figures to the model after every write (WORKLOG D198): the
    guard reads its renderer, which may divide only by the 30-day longest (the run spike)."""
    assert domain_rules.check_audit_has_no_acwr().ok
    path = scratch_tree / DOSE_RENDERER
    path.write_text(path.read_text(encoding="utf-8") + plant, encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and finding in result.detail, result.detail


@pytest.mark.parametrize("old, new", [
    # the post-review's plants (D201): a percentage under neutral names, in the difference functions
    ("    return _signed(round(planned) - round(other))\n",
     "    return _signed(round((planned - other) * 100 / other))\n"),
    ("    endurance = row.baseline_weekly_minutes_28d is not None\n",
     "    endurance = row.baseline_weekly_minutes_28d is not None\n"
     "    share = row.planned_minutes / row.session_count\n"),
    ("    was, now = _ramp_row(before, sport), _ramp_row(after, sport)\n",
     "    was, now = _ramp_row(before, sport), _ramp_row(after, sport)\n    half = 1\n    half //= 2\n"),
])
def test_a_division_in_a_difference_function_fails_whatever_its_operands_are_named(scratch_tree, old, new):
    path = scratch_tree / DOSE_RENDERER
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "divides" in result.detail and "a difference function" in result.detail, result.detail


def test_a_difference_function_gone_missing_fails(scratch_tree):
    path = scratch_tree / DOSE_RENDERER
    path.write_text(path.read_text(encoding="utf-8").replace("def _less(", "def _minus("), encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "no function _less" in result.detail, result.detail


@pytest.mark.parametrize("plant", [
    "\ndef _x(row):\n    return row.planned_minutes - row.baseline_weekly_minutes_28d\n",
    "\ndef _x(vs_avg_28d, avg, row):\n    return vs_avg_28d - avg, row.planned_minutes - row.prev_week_done_minutes\n",
    "\ndef _x(row):\n    return row.total_planned_minutes / 60\n",
])
def test_the_dose_renderer_may_subtract_a_baseline(scratch_tree, plant):
    """The difference columns are planned minus a baseline (D201): a subtraction passes, as does an hour
    conversion of a figure that is no baseline."""
    path = scratch_tree / DOSE_RENDERER
    path.write_text(path.read_text(encoding="utf-8") + plant, encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert result.ok, result.detail


def test_the_dose_renderer_may_say_why_the_ratio_is_absent_and_must_exist(scratch_tree):
    path = scratch_tree / DOSE_RENDERER
    differences = "".join(f"\n\ndef {name}(planned, other):\n    return planned - other\n"
                          for name in domain_rules.DOSE_DIFFERENCE_FUNCTIONS)
    path.write_text('"""Never a wow_ratio here."""\n\n\ndef spike(run):\n'
                    '    return run.longest_planned_minutes / run.longest_minutes_30d\n' + differences,
                    encoding="utf-8")
    assert domain_rules.check_audit_has_no_acwr().ok
    path.unlink()
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "teach this check" in result.detail, result.detail


@pytest.mark.parametrize("target, plant, finding", [
    ("traen/analytics/forecast/models.py", "\n\nclass _Week:\n    acwr: float | None = None\n", "acwr"),
    ("traen/analytics/forecast/projection.py", "\n_KEY = 'ramp_pct'\n", "ramp_pct"),
    ("traen/analytics/load.py", '\n_COLUMNS = ["load_change_pct"]\n', "load_change_pct"),
    ("traen/app/tools/reads.py", '\n_SHOWN = [("acwr", "acwr")]\n', "acwr"),
    ("traen/coach/forecast_read.py", "\n\ndef _x(week):\n    return week.ramp_pct\n", "ramp_pct"),
    ("traen/analytics/audit/models.py", "\n\nclass _Ramp:\n    wow_ratio: float | None = None\n", "wow_ratio"),
    ("traen/analytics/audit/ramp.py", "\n\ndef _x(row):\n    return getattr(row, 'wow_ratio')\n", "wow_ratio"),
    ("traen/analytics/load.py", "\n\ndef _x(load_change_pct=None):\n    return load_change_pct\n", "load_change_pct"),
    # the acute:chronic ratio's other names, the incident's own rename (#425) among them, in a load tool
    ("traen/analytics/load.py", "\n_ROW = {'chronic_ratio': None}\n", "chronic_ratio"),
    ("traen/app/tools/reads.py", '\n_ROW = {"acute_chronic": None, "chronic_ramp": None}\n', "acute_chronic"),
    # the ratio under a name no list holds: a CTL or an ATL divided, or divided by
    ("traen/analytics/forecast/projection.py", "\n\ndef _x(atl, ctl):\n    return atl / ctl\n",
     "divides atl by ctl"),
    ("traen/analytics/load.py", "\n\ndef _x(point):\n    return round(point.atl / point.ctl, 2)\n",
     "divides point.atl by point.ctl"),
    ("traen/coach/forecast_read.py", "\n\ndef _x(row, form):\n    form //= row['fx_ctl']\n    return form\n",
     "divides form by row['fx_ctl']"),
    # a subpackage a package grows is read with it
    ("traen/analytics/forecast/per_sport/__init__.py", "\nacwr = None\n", "acwr"),
])
def test_no_load_tool_or_audit_spells_a_ratio_field(scratch_tree, target, plant, finding):
    """WORKLOG D227: `training_forecast`'s `acwr` and `ramp_pct`, `training_load`'s `acwr` and
    `load_change_pct` and the audit's `wow_ratio` left the tools (E-S20, E-S35); the guard fails each
    coming back, as a name or as a string a dump's key or a `getattr` would take, and the ratio itself
    under a new name, a CTL or an ATL divided in a load tool."""
    assert domain_rules.check_audit_has_no_acwr().ok
    path = scratch_tree / target
    path.parent.mkdir(exist_ok=True)
    path.write_text((path.read_text(encoding="utf-8") if path.exists() else "") + plant, encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and f"{target}:" in result.detail and finding in result.detail, result.detail


@pytest.mark.parametrize("plant", [
    # a division beside a CTL, not of one: the 28-day minutes per week, as `per_sport_state` gives them
    "\n\ndef _x(ctl, minutes_28d):\n    return ctl - minutes_28d / 4.0\n",
    # a word that holds the letters, not the name
    "\n\ndef _x(exactly, atlas):\n    return exactly / atlas\n",
])
def test_a_load_tool_may_divide_beside_a_ctl(scratch_tree, plant):
    path = scratch_tree / "traen/analytics/load.py"
    path.write_text(path.read_text(encoding="utf-8") + plant, encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert result.ok, result.detail


def test_a_load_tools_docstring_may_say_why_a_ratio_is_absent_and_its_module_must_exist(scratch_tree):
    path = scratch_tree / "traen/coach/forecast_read.py"
    text = path.read_text(encoding="utf-8")
    assert text.startswith('"""')
    path.write_text('"""No acwr and no ramp_pct here (E-S20). ' + text[3:], encoding="utf-8")
    assert domain_rules.check_audit_has_no_acwr().ok
    path.unlink()
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "traen/coach/forecast_read.py is missing" in result.detail, result.detail


def test_an_audit_entry_the_check_cannot_find_fails(scratch_tree):
    """Renamed or moved without the assembler, the entry would leave the guard silently."""
    (scratch_tree / AUDIT_ENTRY).write_text("def build_dated_audit():\n    return None\n", encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "teach this check" in result.detail, result.detail


# ── the running spike check runs ─────────────────────────────────────────────


def test_the_spike_check_runs_on_a_return_from_a_break():
    """Thin recent history used to silence the spike rule — the one case where a
    single long run is most likely to be a spike (Frandsen et al. 2025). No minutes line marks it a
    return from a break and no note says what to do: the 28-day average is the fact (D243, E-S231)."""
    section, flags = _ramp(_run_week(60), _base(10.0, longest_30d=40.0))
    (flag,) = [f for f in flags if f.code == "LONG_RUN_SPIKE"]
    assert flag.severity == "warning" and "1.50x" in flag.message
    assert next(s for s in section.sports if s.sport == "run").baseline_weekly_minutes_28d == 10.0
    assert not any("return" in n or "treat" in n for n in section.notes)
    assert not any("treat" in f.message or "return-from-break" in f.message for f in flags)


def test_a_run_with_no_reference_says_the_spike_check_had_nothing_to_compare():
    """No run in the last 30 days: an info says so instead of a comparison (science pre-review R1
    item 9), with the last run on record or none (D243); no note repeats it."""
    section, flags = _ramp(_run_week(60), _base(0.0))
    (flag,) = [f for f in flags if f.code == "LONG_RUN_SPIKE"]
    assert flag.severity == "info" and "no run on record in the last 30 days" in flag.message
    assert flag.message.endswith("; no run on record in the year before.")
    assert not any("spike check has no reference" in n for n in section.notes)


def test_the_spike_check_is_for_running_only():
    week = parse_week_text(week_yaml("2026-W28", [
        endurance_session(sport="bike", day="sat", minutes=300, workout_type="endurance", sid="s_honest0002"),
    ]))
    baselines = {"bike": SportBaselines(sport="bike", weekly_avg_minutes_28d=100.0, weekly_avg_load_28d=100.0,
                                        longest_minutes_30d=60.0)}
    _, flags = _ramp(week, baselines)
    assert not [f for f in flags if f.code == "LONG_RUN_SPIKE"]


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
