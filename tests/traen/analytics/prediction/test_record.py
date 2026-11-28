"""The prediction record itself (session stimulus W2c; the doc's W2 item 6): what it holds,
the table hashes computed from data at import, the 4 KB budget, the never-refuse rule, and
reading the record in force at an activity's start.

The write-path and plan_compare criteria are in ``tests/traen/test_prediction_record.py``.
"""

from __future__ import annotations

import datetime as dt
import json
from types import MappingProxyType

import pytest

from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session, warmup
from traen.analytics.forecast.models import ExecutedInstrument
from traen.analytics.prediction import record as R
from traen.analytics.prediction.models import RECORD_BUDGET_BYTES, PredictionRecord
from traen.analytics.prediction.scoring import (
    NO_RECORD,
    NO_REVISION_BEFORE,
    RevisionStamp,
    anchors_changed,
    record_in_force,
)
from traen.analytics.prediction.snapshot import AnchorProvenance, AnchorSnapshot
from traen.analytics.prediction.tables import REGISTERED_TABLES, TABLE_HASHES, content_hash
from traen.intensity_domains import DOMAIN_TABLE, ZoneClass
from traen.plan.schema import PlannedSession

UTC = dt.timezone.utc
READ_ON = dt.date(2026, 7, 6)


def _snapshot(**anchors: float) -> AnchorSnapshot:
    provenance = {
        k: AnchorProvenance(value=v, source="protocol_test", date=READ_ON - dt.timedelta(days=10), confidence="high")
        for k, v in anchors.items()
    }
    base = AnchorSnapshot.from_values(dict(anchors), read_on=READ_ON, build="abc123")
    return base.model_copy(update={
        "anchors": provenance,
        "instrument": ExecutedInstrument(run="pace", bike="power", resting_hr=48.0,
                                         resting_hr_observed_on=READ_ON - dt.timedelta(days=1)),
    })


def _steady_ride():
    """3 x 12 min at 85 % of FTP (Coggan Z3, the one enabled expected-HR cell) with rests."""
    return session(
        "bike", "tempo", warmup(10, pct=55), rep(3, seg(min_=12, pct=85), rest(min_=4)), cooldown(10, pct=55)
    )


# ── what a record holds ───────────────────────────────────────────────────────


def test_a_record_holds_the_analysis_the_load_the_expectations_and_its_inputs():
    snap = _snapshot(ftp=250.0, lthr_bike=160.0, lt1_power=180.0, threshold_speed=4.0)
    record = R.predict(_steady_ride(), snap)
    assert record.status == "predicted" and record.build == "abc123"
    # W1's prescription analysis.
    assert record.analysis.computed_class == "tempo"
    assert record.analysis.resolution == "clean"
    assert record.analysis.domain_minutes["mid"] == pytest.approx(36.0)
    assert record.analysis.effective_intensity in ("hard", "quality", "easy")
    # The forecast load and its basis.
    # The rests carry no target: the open fallback, named in the basis.
    assert record.load.tss > 0 and record.load.confidence == "low" and record.load.basis == ["open_fallback"]
    # W2b's expected HR per steady bout (bike Z3 is enabled) and expected RPE per work bout.
    ((steady),) = record.expected_hr  # three identical bouts, one entry
    assert len(steady.orders) == 3 and steady.bout == "720s@85%/ftp" and steady.hr.zone == "Z3"
    assert (steady.hr.low_bpm, steady.hr.high_bpm) == (134, 152)
    assert [len(g.orders) for g in record.expected_rpe] == [3]
    # Its inputs: the bike's anchors only, each with its provenance; the LT1 fraction and
    # its source; the instrument and the resting HR with the day it was observed.
    assert set(record.inputs.anchors) == {"ftp", "lthr_bike", "lt1_power"}
    assert record.inputs.anchors["ftp"].source == "protocol_test"
    assert record.inputs.anchors["ftp"].confidence == "high"
    assert record.inputs.lt1.fraction == pytest.approx(0.72) and record.inputs.lt1.source == "lt1_power"
    assert record.inputs.instrument == "power"
    assert record.inputs.resting_hr.bpm == 48.0
    assert record.inputs.resting_hr.observed_on == READ_ON - dt.timedelta(days=1)
    assert record.inputs.read_on == READ_ON


def test_the_forecast_basis_names_the_executed_instrument():
    """W3c's tokens are the recorded basis: an HR-anchored ride with a power meter forecasts
    on the mapped power; without an FTP even stale, on the HR load model."""
    ride = session("bike", "endurance", seg(min_=40, zone="Z2", of="lthr_bike"))
    power = R.predict(ride, _snapshot(ftp=250.0, lthr_bike=160.0))
    assert "hr_mapped_to_power" in power.load.basis and power.inputs.instrument == "power"
    hr_only = _snapshot(lthr_bike=160.0).model_copy(update={"instrument": ExecutedInstrument(run="hr", bike="hr")})
    hr = R.predict(ride, hr_only)
    assert "hr_load_trimp_lthr" in hr.load.basis and hr.inputs.instrument == "hr"


def test_every_registered_table_hash_is_on_the_record():
    record = R.predict(_steady_ride(), _snapshot(ftp=250.0))
    assert set(record.tables) == set(REGISTERED_TABLES)
    assert record.tables == dict(TABLE_HASHES)
    assert {"domain_table", "workout_type_table", "hr_correspondence", "drift_allowance", "rpe_tables",
            "load_model"} <= set(record.tables)


def test_a_declared_zone_set_is_recorded_and_the_defaults_are_named_by_their_hash():
    declared = {("bike", "power"): [{"name": "Z1", "lower": 0.0, "upper": 0.6},
                                    {"name": "Z2", "lower": 0.6, "upper": 0.8},
                                    {"name": "Z3", "lower": 0.8, "upper": 0.95},
                                    {"name": "Z4", "lower": 0.95, "upper": 1.05},
                                    {"name": "Z5", "lower": 1.05, "upper": 1.2},
                                    {"name": "Z6", "lower": 1.2, "upper": None}],
                ("run", "pace"): [{"name": "Z1", "lower": 0.0, "upper": 0.8}]}
    snap = _snapshot(ftp=250.0).model_copy(update={"zone_sets": declared})
    record = R.predict(_steady_ride(), snap)
    assert list(record.inputs.zone_sets) == ["bike/power"]  # the session's sport only
    assert record.inputs.zone_sets["bike/power"][0] == ("Z1", 0.0, 0.6)
    assert R.predict(_steady_ride(), _snapshot(ftp=250.0)).inputs.zone_sets == {}


def test_a_record_stays_under_4_kb():
    """The doc's budget, on the plausible large cases.

    - A run of 40 reps in four distinct sets, with every run anchor and its provenance and
      both declared run zone sets. No run cell is enabled, so it carries no expected-HR
      entry.
    - A bike pyramid of eight distinct steady Z3 bouts (the enabled cell), so eight
      expected-HR entries.

    The phase-4 review (P4-08) measured the bound: each distinct steady Z3 bout adds about
    170 bytes, so a ride passes 4 KB only at 16 distinct steady bouts of 6 min or more.
    The next test pins what happens then."""
    snap = _snapshot(threshold_speed=4.2, lthr_run=172.0, lt1_speed=3.4, max_hr_run=195.0)
    zones = [{"name": n, "lower": lo, "upper": hi} for n, lo, hi in (
        ("Z1", 0.0, 0.78), ("Z2", 0.78, 0.88), ("Z3", 0.88, 0.94), ("Z4", 0.94, 1.0), ("Z5a", 1.0, 1.03),
        ("Z5b", 1.03, 1.11), ("Z5c", 1.11, None))]
    snap = snap.model_copy(update={"zone_sets": {("run", "pace"): zones, ("run", "heart_rate"): zones}})
    big = session(
        "run", "mixed", warmup(15, pct=70),
        rep(20, seg(m=400, pct=105), rest(sec=90)),
        rep(10, seg(m=200, pct=112), rest(sec=60)),
        rep(10, seg(min_=3, pct=95), rest(min_=1)),
        seg(min_=20, pct=85), cooldown(10, pct=65),
    )
    stored = R.prediction_for_write(big, snap, failed=None)
    assert stored["status"] == "predicted"
    assert R.record_bytes(stored) < RECORD_BUDGET_BYTES
    # A bike pyramid of eight distinct steady Z3 bouts: eight expected-HR entries.
    ride_snap = _snapshot(ftp=250.0, lthr_bike=160.0, lt1_power=180.0, max_hr_bike=190.0)
    pyramid = session("bike", "tempo", warmup(10, pct=55),
                      *(step for m in range(6, 14) for step in (seg(min_=m, pct=85), rest(min_=2))),
                      cooldown(10, pct=55))
    ride = R.prediction_for_write(pyramid, ride_snap, failed=None)
    assert len(ride["expected_hr"]) == 8
    assert R.record_bytes(ride) < RECORD_BUDGET_BYTES


def test_an_over_budget_record_is_stored_whole_and_logged():
    """Twenty distinct steady Z3 bouts in one ride overrun 4 KB. The record is still stored
    whole, never truncated and never a refusal, and the overrun is logged at warning."""
    import structlog

    snap = _snapshot(ftp=250.0, lthr_bike=160.0, lt1_power=180.0, max_hr_bike=190.0)
    steps = [step for m in range(6, 26) for step in (seg(min_=m, pct=85), rest(min_=2))]
    ride = session("bike", "tempo", warmup(10, pct=55), *steps, cooldown(10, pct=55))
    with structlog.testing.capture_logs() as logs:
        stored = R.prediction_for_write(ride, snap, failed=None)
    assert stored["status"] == "predicted" and len(stored["expected_hr"]) == 20
    assert R.record_bytes(stored) > RECORD_BUDGET_BYTES
    assert "plan write prediction over budget" in [e["event"] for e in logs if e["log_level"] == "warning"]


def test_the_sport_reference_is_hashed_with_the_one_table():
    """Which zone system a sport's RPE, open and analysis readings band in is a mapping every
    prediction applies, so the domain table's hash covers it (the phase-4 review, P4-07)."""
    from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT

    data = dict(REGISTERED_TABLES["domain_table"])
    assert data["sport_reference"] == DEFAULT_REFERENCE_FOR_SPORT
    moved = {**data, "sport_reference": {**DEFAULT_REFERENCE_FOR_SPORT, "run": ("run", "heart_rate")}}
    assert content_hash(moved) != TABLE_HASHES["domain_table"]


def test_the_vo2max_effort_rule_is_hashed_with_the_classifier():
    """W4a's effort rule is a classifier rule every prescription analysis applies: the
    8-minute cut and the 30-s gap that does not break an effort are registered in the
    classifier's rules, so changing either one moves the ``prescription_rules`` hash."""
    from traen.transformers import bout_detector, domain_classifier

    rules = dict(REGISTERED_TABLES["prescription_rules"])
    classifier = dict(rules["classifier"])
    assert classifier["vo2max_max_effort_minutes"] == domain_classifier.VO2MAX_MAX_EFFORT_MINUTES
    assert classifier["effort_gap_seconds"] == bout_detector._MIN_RECOVERY_GAP
    assert content_hash(rules) == TABLE_HASHES["prescription_rules"]
    for key, moved in (("vo2max_max_effort_minutes", 9.0), ("effort_gap_seconds", 45)):
        changed = {**rules, "classifier": {**classifier, key: moved}}
        assert content_hash(changed) != TABLE_HASHES["prescription_rules"]


# ── the table hashes ──────────────────────────────────────────────────────────


def test_a_table_hash_is_computed_from_its_data():
    """Equal data hashes equal, whatever object holds it; one changed entry moves the hash.
    No version string stands in for the data, so a changed table cannot keep an old hash."""
    assert TABLE_HASHES["domain_table"] == content_hash(REGISTERED_TABLES["domain_table"])
    copy = {key: dict(zones) for key, zones in DOMAIN_TABLE.items()}
    assert content_hash(copy) == content_hash(DOMAIN_TABLE)
    copy[("bike", "power")]["Z4"] = ZoneClass(domain="high", label="threshold")
    assert content_hash(copy) != content_hash(DOMAIN_TABLE)
    assert content_hash(MappingProxyType({"a": frozenset({2, 1})})) == content_hash({"a": [1, 2]})


# ── what a record is computed from (review D1) ────────────────────────────────

#: The session fields a prediction does not read: a revision changing only these carries the
#: record in force forward.
NOT_INPUTS = ("id", "day", "title", "purpose", "export_to_garmin", "export_zwo")


def test_the_prediction_inputs_are_exactly_what_predict_reads():
    """``PREDICTION_INPUTS`` is the carry-forward predicate, so it must be what ``predict`` is
    computed from: every session field is either an input or named here as not one (a new
    field must be decided), and changing every non-input field leaves the record byte for byte
    the same under one snapshot."""
    assert set(R.PREDICTION_INPUTS) | set(NOT_INPUTS) == set(PlannedSession.model_fields)
    assert not set(R.PREDICTION_INPUTS) & set(NOT_INPUTS)
    snap = _snapshot(ftp=250.0, lthr_bike=160.0)
    ride = _steady_ride()
    other = ride.model_copy(update={
        "id": "s_other00001", "day": "sat", "title": "renamed", "purpose": "another purpose",
        "export_to_garmin": not ride.export_to_garmin, "export_zwo": not ride.export_zwo,
    })
    assert json.dumps(R.predict(other, snap).stored()) == json.dumps(R.predict(ride, snap).stored())
    shorter = session("bike", "tempo", warmup(10, pct=55), rep(2, seg(min_=12, pct=85), rest(min_=4)),
                      cooldown(10, pct=55))
    assert R.predict(shorter, snap).stored() != R.predict(ride, snap).stored()


def test_same_inputs_compares_the_sport_and_the_prescription_only():
    base = {"id": "s_x", "iso_week": "2026-W40", "ordinal": 0, "day": "tue", "sport": "bike", "title": "a",
            "purpose": "p", "export_to_garmin": True, "export_zwo": False, "prescription": {"n": 1}}
    moved = {**base, "ordinal": 3, "day": "wed", "iso_week": "2026-W41", "title": "b", "purpose": "q",
             "export_zwo": True}
    assert R.same_inputs(base, moved)
    assert not R.same_inputs(base, {**base, "prescription": {"n": 2}})
    assert not R.same_inputs(base, {**base, "sport": "run"})
    assert not R.same_inputs(None, base)  # a creation is a new input


# ── never refusing the write ──────────────────────────────────────────────────


def test_no_record_for_a_sport_that_is_not_predicted():
    strength = session("bike", "endurance", seg(min_=60, pct=65)).model_copy(update={"sport": "strength"})
    assert R.prediction_for_write(strength, _snapshot(ftp=250.0), failed=None) is None


def test_an_hr_authored_bout_records_its_expected_power_once_per_distinct_bout():
    """W2b's expected power or pace of an HR- or RPE-authored bout is a prediction too (the
    doc's W2 item 3), so the record keeps it, keyed on the bouts' orders, as the session
    view reads it; a power-authored bout has none."""
    ride = session(
        "bike", "endurance", warmup(10, pct=55), rep(2, seg(min_=15, zone="Z2", of="lthr_bike"), rest(min_=3)),
    )
    record = R.predict(ride, _snapshot(ftp=250.0, lthr_bike=160.0))
    ((group),) = record.expected_output
    assert len(group.orders) == 2  # the two identical reps, one entry
    assert group.output.metric == "power" and group.output.of == "ftp" and group.output.source == "hr"
    assert R.predict(_steady_ride(), _snapshot(ftp=250.0, lthr_bike=160.0)).expected_output == []


def test_a_failed_anchor_read_records_not_predicted():
    stored = R.prediction_for_write(_steady_ride(), None, failed="OperationalError")
    assert stored == {"v": 1, "status": "not_predicted", "reason": "anchors unavailable (OperationalError)",
                      "tables": {}, "expected_hr": [], "expected_rpe": [], "expected_output": []}


def test_a_prediction_that_raises_records_not_predicted(monkeypatch):
    def boom(*_a, **_k):
        raise ZeroDivisionError

    monkeypatch.setattr(R, "analyse_session", boom)
    stored = R.prediction_for_write(_steady_ride(), _snapshot(ftp=250.0), failed=None)
    assert stored["status"] == "not_predicted" and stored["reason"] == "prediction failed (ZeroDivisionError)"
    assert stored["build"] == "abc123"


def test_the_stored_form_reads_back_as_the_record():
    record = R.predict(_steady_ride(), _snapshot(ftp=250.0, lthr_bike=160.0))
    stored = json.loads(json.dumps(record.stored()))
    assert PredictionRecord.model_validate(stored) == record


# ── the record in force ───────────────────────────────────────────────────────

_T0 = dt.datetime(2026, 7, 6, 6, 0, tzinfo=UTC)


def _stamp(n: int, hours: float, prediction: dict | None, *, tombstone: bool = False) -> RevisionStamp:
    return RevisionStamp(session_id="s_p", revision=n, issued=_T0 + dt.timedelta(hours=hours),
                         prediction=prediction, tombstone=tombstone)


def _stored(tss: float) -> dict:
    record = R.predict(_steady_ride(), _snapshot(ftp=250.0))
    return record.model_copy(update={"load": record.load.model_copy(update={"tss": tss})}).stored()


def test_the_record_in_force_is_the_latest_issued_before_the_start():
    revisions = [_stamp(1, 0, _stored(50.0)), _stamp(2, 2, _stored(60.0)), _stamp(3, 5, _stored(70.0))]
    start = (_T0 + dt.timedelta(hours=3)).replace(tzinfo=None)  # naive is UTC
    in_force = record_in_force(revisions, at=start)
    assert in_force.ref == "s:s_p@2" and in_force.record.load.tss == 60.0
    assert record_in_force(revisions, at=None).record.load.tss == 70.0  # no activity yet: the latest


def test_not_predicted_reads_why():
    early = (_T0 - dt.timedelta(hours=1)).replace(tzinfo=None)
    assert record_in_force([_stamp(1, 0, _stored(50.0))], at=early).reason == NO_REVISION_BEFORE
    legacy = record_in_force([_stamp(1, 0, None)], at=None)
    assert not legacy.predicted and legacy.reason == NO_RECORD and legacy.ref == "s:s_p@1"
    failed = R.not_predicted("anchors unavailable (OperationalError)").stored()
    assert record_in_force([_stamp(1, 0, failed)], at=None).reason == "anchors unavailable (OperationalError)"
    assert not record_in_force([_stamp(1, 0, _stored(5.0)), _stamp(2, 1, None, tombstone=True)], at=None).predicted


def test_an_anchor_that_changed_is_named_and_nothing_else():
    record = R.predict(_steady_ride(), _snapshot(ftp=250.0, lthr_bike=160.0))
    assert anchors_changed(record, "bike", {"ftp": 250.0, "lthr_bike": 160.0, "css": 1.2}) is None
    assert anchors_changed(record, "bike", {"ftp": 262.0, "lthr_bike": 160.0}) == "ftp 250 -> 262"
    assert anchors_changed(record, "bike", {"ftp": 250.0}) == "lthr_bike 160 -> none"


def test_a_changed_anchor_is_named_as_every_tool_names_it():
    """The record keys an anchor by the resolver's field (``threshold_speed``, ``max_hr_run``);
    the note week_review publishes names it as thresholds does (the toolkit evaluation's one
    vocabulary), and the stored record keeps its keys."""
    run = R.predict(session("run", "tempo", warmup(10, pct=70), seg(min_=20, pct=90), cooldown(10, pct=70)),
                    _snapshot(threshold_speed=3.9, max_hr_run=190.0))
    assert set(run.inputs.anchors) == {"threshold_speed", "max_hr_run"}
    assert anchors_changed(run, "run", {"threshold_speed": 4.0, "max_hr_run": 190.0, "lt1_speed": 3.3}) == (
        "threshold_pace 3.9 -> 4; lt1_pace none -> 3.3"
    )
    ride = R.predict(_steady_ride(), _snapshot(ftp=250.0, max_hr_bike=185.0))
    assert anchors_changed(ride, "bike", {"ftp": 250.0, "max_hr_bike": 188.0}) == "hr_max_bike 185 -> 188"
