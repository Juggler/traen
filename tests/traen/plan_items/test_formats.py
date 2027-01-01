"""The plan store's item formats (P2-FORMATS-SPEC §2): one model per kind, made-up content only.

Each kind takes a minimal valid item; each test then bends one field. What a named write check owns
(a cap, an empty required text, a phase's Monday) is not a ``ValidationError`` here: ``text_faults``
finds the texts, and the rest is the write's (PR 5).
"""

from __future__ import annotations

import inspect
import typing
from datetime import date

import pytest
from pydantic import BaseModel, ValidationError

from tests.traen.plan_items.examples import I1, I2, I3, MINIMAL
from traen.app.tools import thresholds
from traen.enums import SportType
from traen.schemas import plan_items as pi


def _item(kind: str, **changes):
    return pi.parse_item({**MINIMAL[kind], **changes})


def _refused(kind: str, **changes) -> str:
    with pytest.raises(ValidationError) as caught:
        _item(kind, **changes)
    return str(caught.value)


# ── the kinds, their spellings and their statuses ────────────────────────────


def test_the_kinds_are_the_counts_views_spellings():
    assert list(pi.ITEM_FORMATS) == [
        "week", "goal", "schedule", "profile", "phase", "rule", "fact", "hypothesis", "episode", "review", "assessment",
        "note", "ask",
    ]
    assert list(typing.get_args(pi.ItemKind)) == list(pi.ITEM_FORMATS)
    # The counts view names seven spellings, the retired `gate` among them, and folds the rest into
    # `other` (PR 852's `_NAMED_KINDS`).
    assert {"rule", "hypothesis", "week", "goal", "phase", "note"} <= set(pi.ITEM_FORMATS)


def test_a_retired_kind_has_no_format_and_says_what_replaces_it():
    assert set(pi.RETIRED_KINDS) == {"gate"} and not set(pi.RETIRED_KINDS) & set(pi.ITEM_FORMATS)
    assert "week's intent" in pi.RETIRED_KINDS["gate"] and "hypothesis" in pi.RETIRED_KINDS["gate"]
    with pytest.raises(ValidationError):
        pi.parse_item({"kind": "gate", "status": "open", "title": "x", "about": I1, "check": "x",
                       "if_pass": "x", "if_not": "x"})


def test_a_rule_is_set_by_the_athlete_or_a_clinician_never_the_planner():
    assert typing.get_args(pi.RuleFormat.model_fields["set_by"].annotation) == ("athlete", "clinician", "not stated")
    assert "set_by" in _refused("rule", set_by="planner")


@pytest.mark.parametrize("kind", list(MINIMAL))
def test_each_minimal_item_parses_to_its_kinds_model(kind):
    item = _item(kind)
    assert type(item) is pi.ITEM_FORMATS[kind] and item.kind == kind and item.id is None
    assert item.after_the_fact is False


def test_the_statuses_are_the_specifications_and_every_kind_can_be_withdrawn():
    assert dict(pi.STATUSES) == {
        "week": ("set", "withdrawn"),
        "goal": ("planned", "done", "did_not_finish", "did_not_start", "dropped", "withdrawn"),
        "schedule": ("standing", "ended", "withdrawn"),
        "profile": ("standing", "ended", "withdrawn"),
        "phase": ("set", "withdrawn"),
        "rule": ("in_force", "lifted", "superseded", "withdrawn"),
        "fact": ("standing", "superseded", "withdrawn"),
        "hypothesis": ("open", "supported", "refuted", "inconclusive", "withdrawn"),
        "episode": ("active", "monitoring", "resolved", "withdrawn"),
        "review": ("written", "withdrawn"),
        "assessment": ("written", "withdrawn"),
        "note": ("open", "closed", "withdrawn"),
        "ask": ("open", "answered", "withdrawn"),
    }
    assert set(pi.OPEN_STATUSES) == set(pi.STATUSES)
    for kind, open_statuses in pi.OPEN_STATUSES.items():
        assert open_statuses <= set(pi.STATUSES[kind]) and "withdrawn" not in open_statuses, kind
    assert pi.OPEN_STATUSES["review"] == frozenset()
    assert pi.OPEN_STATUSES["episode"] == {"active", "monitoring"}


def test_every_kind_and_status_fits_the_tables_shape_check():
    import re

    shape = re.compile(pi.SHAPE_PATTERN)
    assert pi.SHAPE_PATTERN == "^[a-z_]{2,24}$" and pi.ITEM_ID_PATTERN == "^i_[a-z0-9]{12}$"
    for kind, statuses in pi.STATUSES.items():
        assert shape.match(kind), kind
        assert all(shape.match(status) for status in statuses), kind


def test_a_status_outside_the_kinds_list_and_an_unknown_kind_are_refused():
    assert "status" in _refused("hypothesis", status="in_force")
    assert "status" in _refused("review", status="open")
    with pytest.raises(ValidationError):
        pi.parse_item({**MINIMAL["note"], "kind": "plan"})


def test_an_unknown_field_is_refused_and_an_item_is_frozen():
    assert "extra" in _refused("note", colour="red").lower()
    item = _item("note")
    with pytest.raises(ValidationError):
        item.title = "changed"


def test_an_item_id_has_the_tables_shape():
    assert _item("note", id="i_0123456789ab").id == "i_0123456789ab"
    for wrong in ("i_0123456789a", "i_0123456789ABC", "x_0123456789ab", "i_0123456789ab\n"):
        _refused("note", id=wrong)


# ── the week ─────────────────────────────────────────────────────────────────


def test_a_week_must_exist():
    assert _item("week", week="2026-W53").week == "2026-W53"  # 2026 has 53 ISO weeks
    for unreal in ("2026-W00", "2026-W54", "2025-W53", "2026-W99"):
        assert "is not an ISO week" in _refused("week", week=unreal), unreal
    for malformed in ("2026W48", "2026-48", "26-W48"):
        _refused("week", week=malformed)


def test_a_weeks_role_is_one_of_five_and_its_hours_are_ordered():
    assert typing.get_args(pi.WeekRole) == ("step", "hold", "unload", "taper", "off")
    _refused("week", role="build")
    assert _item("week", hours={"min": 6, "max": 8}).hours.max == 8
    assert "below min" in _refused("week", hours={"min": 8, "max": 6})
    _refused("week", hours={"min": -1, "max": 2})


# ── conditionals the format owns (FORMAT), both branches ─────────────────────


def test_an_official_time_only_on_a_goal_that_is_done():
    assert _item("goal", status="done", official_time_s=2403).official_time_s == 2403
    assert "only on a goal that is done" in _refused("goal", official_time_s=2403)
    # A withdrawn goal keeps what it stated: an undo withdraws a done goal its write created.
    assert _item("goal", status="withdrawn", official_time_s=2403).official_time_s == 2403
    assert "only on a goal that is done" in _refused("goal", status="dropped", official_time_s=2403)
    _refused("goal", status="done", official_time_s=0)


def test_a_superseded_fact_names_its_successor():
    assert _item("fact", status="superseded", superseded_by=I3).superseded_by == I3
    assert "superseded_by" in _refused("fact", status="superseded")


def test_a_resolved_episode_states_its_last_day():
    assert _item("episode", status="resolved", closed_on="2026-11-22").closed_on == date(2026, 11, 22)
    assert "closed_on" in _refused("episode", status="resolved")


def test_an_answered_ask_states_its_answer():
    assert _item("ask", status="answered", answer="better").answer == "better"
    assert "answer" in _refused("ask", status="answered")


def test_a_fact_window_is_ordered():
    window = {"starts_on": "2026-11-20", "ends_on": "2026-11-27", "sports_closed": ["run"]}
    assert _item("fact", window=window).window.sports_closed == ["run"]
    assert "before starts_on" in _refused("fact", window={**window, "ends_on": "2026-11-19"})
    assert _item("fact", window={**window, "ends_on": None}).window.ends_on is None


def test_what_the_write_checks_own_is_left_to_them():
    # A phase on a Tuesday (PHASE_WEEKS), a restriction without its own texts (REQUIRED_TEXT), a
    # hypothesis closed without its outcome (VERDICT_NO_EVIDENCE): each parses, for its named code.
    assert _item("phase", starts_on="2026-11-24").starts_on.weekday() == 1
    assert _item("rule", rule_class="restriction").protects is None
    assert _item("hypothesis", status="supported").outcome is None


# ── "not stated" ─────────────────────────────────────────────────────────────


def test_not_stated_is_one_spelling():
    assert pi.NOT_STATED == "not stated"


def test_the_typed_fields_that_admit_not_stated():
    rule = _item("rule", set_by="not stated", sports="not stated", review_on="not stated")
    assert (rule.set_by, rule.sports, rule.review_on) == ("not stated",) * 3
    assert _item("rule", sports="all", review_on="standing").review_on == "standing"
    assert _item("ask", waits_on="not stated").waits_on == "not stated"
    assert _item("hypothesis", check_on="not stated").check_on == "not stated"
    assert _item("episode", next_check_on="not stated").next_check_on == "not stated"
    # History without a day (package 4, C; E-S106).
    assert _item("fact", said_on="not stated").said_on == "not stated"
    assert _item("episode", status="resolved", closed_on="not stated").closed_on == "not stated"
    assert _item("rule").review_on == date(2026, 12, 1)


@pytest.mark.parametrize(("kind", "field"), [
    ("goal", "on"), ("goal", "priority"), ("schedule", "starts_on"), ("phase", "starts_on"),
    ("rule", "rule_class"), ("fact", "said_by"), ("episode", "episode_type"),
    ("episode", "rests_on"), ("review", "on"), ("ask", "due_on"), ("week", "role"), ("week", "week"),
])
def test_not_stated_is_refused_by_every_other_typed_field(kind, field):
    _refused(kind, **{field: "not stated"})


def test_rule_sports_is_a_list_of_sports_or_one_word():
    assert _item("rule", sports=["run", "bike"]).sports == ["run", "bike"]
    _refused("rule", sports=[])
    _refused("rule", sports=["rowing"])
    _refused("rule", sports="run")


def test_an_episodes_onset_is_a_date_or_a_short_text():
    assert _item("episode").onset == date(2026, 11, 10)
    assert _item("episode", onset="after the hill session").onset == "after the hill session"
    _refused("episode", onset="x" * 121)


@pytest.mark.parametrize(("kind", "field"), [
    ("rule", "protects"), ("rule", "missing_report"), ("hypothesis", "would_change"), ("episode", "current_state"),
    ("goal", "target"), ("hypothesis", "evidence"),
])
def test_exactly_not_stated_passes_every_required_text(kind, field):
    restriction = {"rule_class": "restriction", "protects": "not stated", "missing_report": "not stated"}
    item = _item(kind, **{**(restriction if kind == "rule" else {}), field: "not stated"})
    assert getattr(item, field) == "not stated"
    assert pi.text_faults(item) == [] and pi.missing_texts(item) == []


# ── texts a status or class makes required ───────────────────────────────────


def test_a_restriction_requires_its_own_texts_and_a_plan_rule_refuses_them():
    restriction = _item("rule", rule_class="restriction")
    assert pi.texts_required_by_state(restriction) == ("protects", "missing_report")
    assert pi.missing_texts(restriction) == ["protects", "missing_report"]
    blank = _item("rule", rule_class="restriction", protects=" ", missing_report="")
    assert pi.missing_texts(blank) == ["protects", "missing_report"]
    assert {f.path for f in pi.text_faults(blank) if f.fault == "empty"} == {"protects", "missing_report"}
    assert pi.missing_texts(_item("rule")) == []
    assert "plan rule states neither" in _refused("rule", protects="the calf")
    assert "missing_report belong" in _refused("rule", missing_report="hold")


def test_a_verdict_requires_its_text_and_withdrawn_is_no_verdict():
    assert pi.missing_texts(_item("hypothesis", status="supported")) == ["outcome"]
    assert pi.missing_texts(_item("hypothesis", status="inconclusive", outcome="not stated")) == []
    assert pi.missing_texts(_item("hypothesis")) == []
    assert pi.missing_texts(_item("hypothesis", status="refuted", outcome="  ")) == ["outcome"]
    assert pi.missing_texts(_item("hypothesis", status="withdrawn")) == []
    assert dict(pi.VERDICT_STATUSES) == {
        "hypothesis": {"supported", "refuted", "inconclusive"},
    }


def test_blank_texts_a_status_requires_are_faults():
    ask = _item("ask", status="answered", answer="   ")
    assert pi.missing_texts(ask) == ["answer"]
    assert pi.text_faults(ask) == [pi.TextFault(path="answer", fault="empty", cap=600, length=3)]
    hypothesis = _item("hypothesis", status="supported", outcome="")
    assert pi.text_faults(hypothesis) == [pi.TextFault(path="outcome", fault="empty", cap=600, length=0)]


# ── measures off the list, read on the raw content ───────────────────────────


def _faults(*refs):
    return pi.measure_faults({**MINIMAL["goal"], "measures": list(refs)})


def test_an_excluded_measure_gets_its_excluded_message():
    [fault] = _faults({"measure": "load_model"}, {"measure": "acwr"})
    assert (fault.index, fault.measure) == (1, "acwr")
    assert fault.message == "acwr is excluded by design"
    [hrv] = _faults({"measure": "overnight_hrv"})
    assert hrv.message.endswith("single nights track adaptation worse than a weekly mean; name hrv_7d")
    assert {f.measure for f in _faults(*({"measure": n} for n in pi.EXCLUDED_MEASURES))} == set(
        pi.EXCLUDED_MEASURES
    )


def test_an_unknown_measure_gets_the_list():
    [fault] = _faults({"measure": "fitness"})
    assert fault.message.startswith("'fitness' is not on the list of measures: threshold, test_result")
    [missing] = _faults({"anchor": "ftp"})
    assert "not on the list" in missing.message


def test_a_test_protocol_with_no_review_rule():
    for protocol in ("ftp_ramp", "lt1_power_talk"):
        [fault] = _faults({"measure": "test_result", "protocol": protocol, "activity_key": "1"})
        assert fault.message == f"test_result protocol {protocol!r}: {pi.NO_REVIEW_RULE}"
    assert _faults({"measure": "test_result", "protocol": "ftp_20min", "activity_key": "1"}) == []


def test_measure_faults_scan_only_kinds_with_measures():
    acwr = [{"measure": "acwr"}]
    for kind in ("goal", "hypothesis"):
        assert [f.measure for f in pi.measure_faults({**MINIMAL[kind], "measures": acwr})] == ["acwr"], kind
    for kind in ("note", "rule", "week", "ask"):
        assert pi.measure_faults({**MINIMAL[kind], "measures": acwr}) == [], kind
    assert pi.measure_faults({"kind": "plan", "measures": acwr}) == []
    assert pi.measure_faults({"kind": "gate", "measures": acwr}) == []  # a retired kind has no format
    assert pi.measure_faults({"measures": acwr}) == []


def test_a_test_result_with_no_protocol_is_left_to_the_format():
    assert _faults({"measure": "test_result", "activity_key": "1"}) == []
    assert _faults({"measure": "test_result", "protocol": 7, "activity_key": "1"}) == []
    _refused("goal", measures=[{"measure": "test_result", "activity_key": "1"}])


def test_measure_faults_leave_the_rest_to_the_format():
    assert _faults({"measure": "best_effort", "sport": "swim", "effort": "400m"}) == []
    assert pi.measure_faults({**MINIMAL["note"]}) == [] and pi.measure_faults("not a mapping") == []
    # Without the scan the same content is only a FORMAT error.
    _refused("goal", measures=[{"measure": "acwr"}])


# ── texts: caps and emptiness ────────────────────────────────────────────────


def _cap(model: type[BaseModel], field: str) -> int | None:
    return next(m.cap for m in model.model_fields[field].metadata if isinstance(m, pi.Prose))


def test_the_caps_are_the_specifications():
    f = pi.ITEM_FORMATS
    assert {_cap(f[k], "title") for k in ("goal", "schedule", "profile", "phase", "rule", "note")} == {120}
    assert (_cap(f["schedule"], "note"), _cap(f["schedule"], "when"), _cap(f["profile"], "note")) == (300, 120, 300)
    assert _cap(f["episode"], "site") == 120
    assert _cap(f["phase"], "method") == 4_000 and _cap(f["note"], "text") == 4_000
    assert _cap(f["review"], "what_happened") == 3_000
    assert _cap(pi.Deviation, "note") == 300 and _cap(pi.Lesson, "text") == 300
    for kind, field in [("week", "intent"), ("goal", "target"), ("fact", "quote"), ("hypothesis", "claim"),
                        ("rule", "protects"), ("ask", "answer"), ("hypothesis", "outcome")]:
        assert _cap(f[kind], field) == 600, (kind, field)


def test_a_text_over_its_cap_is_a_fault_not_a_format_error():
    item = _item("note", text="x" * 4_001, title="y" * 120)
    assert pi.text_faults(item) == [pi.TextFault(path="text", fault="over_cap", cap=4_000, length=4_001)]
    assert pi.text_faults(_item("note", text="x" * 4_000)) == []


def test_a_phases_method_is_capped_on_its_sum():
    method = {"run": "r" * 2_000, "bike": "b" * 2_000}
    assert pi.text_faults(_item("phase", method=method)) == []
    faults = pi.text_faults(_item("phase", method={**method, "all": "a"}))
    assert faults == [pi.TextFault(path="method", fault="over_cap", cap=4_000, length=4_001)]


def test_an_empty_required_text_is_a_fault_and_an_absent_optional_one_is_not():
    faults = pi.text_faults(_item("goal", target="  ", course=None))
    assert faults == [pi.TextFault(path="target", fault="empty", cap=600, length=2)]


def test_a_present_optional_text_left_blank_is_a_fault():
    assert pi.text_faults(_item("goal", course=" ")) == [pi.TextFault(path="course", fault="empty", cap=600, length=1)]


def test_nested_texts_are_found_with_their_index():
    review = _item("review", deviations=[
        {"session": "s_abcdefghij", "cause": "fatigue", "note": "ok"},
        {"cause": "life", "note": "n" * 301},
    ], lessons=[{"text": "", "changed": I1}])
    assert pi.text_faults(review) == [
        pi.TextFault(path="deviations.1.note", fault="over_cap", cap=300, length=301),
        pi.TextFault(path="lessons.0.text", fault="empty", cap=300, length=0),
    ]


# ── the review, the ask, links ───────────────────────────────────────────────


def test_a_reviews_about_is_an_item_or_a_bare_week():
    assert _item("review", about=I1).about == I1
    assert _item("review", about="2026-W47").about == "2026-W47"
    _refused("review", about="2026-W54")
    _refused("review", about="i_short")


def test_a_deviations_cause_is_typed_with_fatigue():
    assert typing.get_args(pi.DeviationCause) == (
        "illness", "injury", "fatigue", "life", "choice", "plan_changed"
    )
    _refused("review", deviations=[{"cause": "tired", "note": "x"}])
    _refused("review", deviations=[{"session": "s_short", "cause": "life", "note": "x"}])


def test_a_lesson_names_what_it_changed():
    _refused("review", lessons=[{"text": "x"}])


def test_the_list_caps():
    _refused("review", deviations=[{"cause": "life", "note": "x"}] * 21)
    _refused("review", lessons=[{"text": "x", "changed": I1}] * 21)
    _refused("goal", measures=[{"measure": "load_model"}] * 9)
    assert len(_item("goal", measures=[{"measure": "load_model"}] * 8).measures) == 8


def test_the_ask_hypothesis_link_is_stored_on_the_ask_only():
    assert _item("ask", hypotheses=[I1, I2]).hypotheses == [I1, I2]
    _refused("ask", hypotheses=["h1"])
    assert not set(pi.ITEM_FORMATS["hypothesis"].model_fields) & {"asks", "ask", "hypotheses"}


def test_a_rules_docstring_says_it_applies_until_lifted_and_who_sets_it():
    doc = inspect.getdoc(pi.RuleFormat)
    assert "A rule applies again until lifted." in doc
    assert "what a present injury or illness, or a clinician, sets" in doc
    assert "never the\nplanner" in doc


# ── measures ─────────────────────────────────────────────────────────────────


def test_the_closed_list_of_measures():
    assert pi.MEASURE_NAMES == (
        "threshold", "test_result", "load_model", "week_volume", "done_of_planned", "session_rpe",
        "efficiency_factor", "hrv_7d", "resting_hr", "checkin_answers", "race_time", "best_effort",
        "longest_session", "body_weight", "w_per_kg", "weekly_sessions", "exercise_best",
    )
    assert not set(pi.MEASURE_NAMES) & set(pi.EXCLUDED_MEASURES)
    assert set(pi.EXCLUDED_MEASURES) == {
        "acwr", "ramp_rate", "monotony", "strain", "rpe_delta", "lt1_proxy", "sleep_score", "stress_score",
        "body_battery", "endurance_score", "vo2max", "training_effect", "hrv_7day_avg", "overnight_hrv",
    }
    assert all("excluded by design" in message for message in pi.EXCLUDED_MEASURES.values())
    assert pi.EXCLUDED_MEASURES["overnight_hrv"].endswith(
        "single nights track adaptation worse than a weekly mean; name hrv_7d"
    )
    assert pi.NO_REVIEW_RULE == "no review rule; name the anchor under threshold"


def _measure(**ref):
    return _item("goal", measures=[ref]).measures[0]


def test_each_measure_parses_with_its_ref_fields():
    cases = [
        {"measure": "threshold", "anchor": "lt1_power"},
        {"measure": "test_result", "protocol": "ftp_20min", "activity_key": "123"},
        {"measure": "test_result", "protocol": "cp_multi_trial", "activity_keys": ["1", "2"]},
        {"measure": "load_model"},
        {"measure": "week_volume", "iso_week": "2026-W47", "sport": "all"},
        {"measure": "done_of_planned", "iso_week": "2026-W47"},
        {"measure": "session_rpe", "session": "s_abcdefghij"},
        {"measure": "session_rpe", "activity_key": "123"},
        {"measure": "efficiency_factor", "sport": "bike", "iso_week": "2026-W47"},
        {"measure": "hrv_7d"},
        {"measure": "resting_hr"},
        {"measure": "checkin_answers", "question": "q_a1b2c3d4e5", "span_days": 90},
        {"measure": "race_time", "goal": I1},
        {"measure": "race_time", "activity_key": "123"},
        {"measure": "best_effort", "sport": "run", "effort": "5km"},
        {"measure": "longest_session", "sport": "swim"},
        {"measure": "body_weight"},
        {"measure": "w_per_kg", "anchor": "critical_power"},
        {"measure": "weekly_sessions", "sport": "all", "at_least": 3},
        {"measure": "exercise_best", "exercise": "pull_up"},
    ]
    assert {c["measure"] for c in cases} == set(pi.MEASURE_NAMES)
    for case in cases:
        assert _measure(**case).measure == case["measure"]


@pytest.mark.parametrize("ref", [
    {"measure": "threshold", "anchor": "lt1_proxy"},
    {"measure": "test_result", "protocol": "ftp_20min"},
    {"measure": "test_result", "protocol": "ftp_20min", "activity_keys": ["1"]},
    {"measure": "test_result", "protocol": "cs_multi_trial", "activity_key": "1"},
    {"measure": "session_rpe"},
    {"measure": "session_rpe", "session": "s_abcdefghij", "activity_key": "1"},
    {"measure": "race_time"},
    {"measure": "race_time", "goal": I1, "activity_key": "1"},
    {"measure": "best_effort", "sport": "swim", "effort": "400m"},
    {"measure": "best_effort", "sport": "bike", "effort": "5km"},
    {"measure": "best_effort", "sport": "run", "effort": "20min"},
    {"measure": "efficiency_factor", "sport": "swim", "iso_week": "2026-W47"},
    {"measure": "checkin_answers", "question": "q_a1b2c3d4e5", "span_days": 91},
    {"measure": "checkin_answers", "question": "q_a1b2c3d4e5", "span_days": 0},
    {"measure": "checkin_answers", "question": "x_1", "span_days": 7},
    {"measure": "w_per_kg", "anchor": "threshold_pace"},
    {"measure": "load_model", "sport": "run"},
])
def test_a_measure_outside_its_ref_shape_is_refused(ref):
    _refused("goal", measures=[ref])


def test_the_lt1_anchors_are_allowed_under_threshold():
    for anchor in ("lt1_power", "lt1_pace", "lt1_pace_swim"):
        assert _measure(measure="threshold", anchor=anchor).anchor == anchor


# ── pins against the code the formats copy (schemas may not import it) ───────


def test_sport_name_is_sport_type():
    assert set(typing.get_args(pi.SportName)) == {s.value for s in SportType}


def test_the_effort_labels_are_the_duration_curves():
    from traen.analytics import duration_curve

    assert list(typing.get_args(pi.BikeEffort)) == list(duration_curve._BIKE_LABELS.values())
    assert list(typing.get_args(pi.RunEffort)) == list(duration_curve._RUN_LABELS.values())


def test_the_reviewed_protocols_are_test_reviews_less_the_refused_ones():
    """test_review also takes the protocols it refuses by name (ftp_ramp, the talk tests: D254), whose
    result is never reviewed, so never a test_result measure."""
    from traen.analytics.threshold_state.config import BATTERY_REVIEW_RULES, PROTOCOL_REVIEW_REFUSALS

    reviewed = typing.get_args(typing.get_type_hints(thresholds.test_review)["protocol"])
    assert set(PROTOCOL_REVIEW_REFUSALS) <= set(reviewed)
    assert set(typing.get_args(pi.ReviewedProtocol)) == set(reviewed) - set(PROTOCOL_REVIEW_REFUSALS)
    assert pi.BATTERY_PROTOCOLS == set(BATTERY_REVIEW_RULES)


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_the_question_ref_is_the_apis_question_id_shape():
    from traen.app.interactions_api import _QUESTION_ID_RE

    assert _QUESTION_ID_RE.pattern == "^q_[0-9a-f]{6,}$"
    for value in ("q_a1b2c3d4e5", "q_abcdef", "q_abc", "q_A1B2C3D4E5", "x_a1b2c3"):
        try:
            _measure(measure="checkin_answers", question=value, span_days=7)
            accepted = True
        except ValidationError:
            accepted = False
        assert accepted == bool(_QUESTION_ID_RE.match(value)), value


def test_the_session_ref_is_the_plans_session_id_shape():
    from traen.schemas.plan_vocabulary import is_session_id

    for value in ("s_abcdefghij", "s_0123456789", "s_ABCDEFGHIJ", "s_abc", "xs_abcdefghij"):
        try:
            _item("review", deviations=[{"session": value, "cause": "life", "note": "x"}])
            accepted = True
        except ValidationError:
            accepted = False
        assert accepted == is_session_id(value), value


# ── names and schemas ────────────────────────────────────────────────────────


def _all_models() -> list[type[BaseModel]]:
    found: list[type[BaseModel]] = []

    def walk(annotation):
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            if annotation not in found:
                found.append(annotation)
                for info in annotation.model_fields.values():
                    walk(info.annotation)
            return
        for arg in typing.get_args(annotation):
            walk(arg)

    for model in pi.ITEM_FORMATS.values():
        walk(model)
    return found


def test_the_walk_reaches_the_nested_models():
    names = {m.__name__ for m in _all_models()}
    assert {"HoursRange", "FactWindow", "Deviation", "Lesson", "WPerKgMeasure", "BestEffortMeasure"} <= names
    assert len(names) == 13 + 5 + 17 + 6  # the kinds, the nested models, the measures, the declared values (D167)


def test_no_field_has_a_banned_name():
    banned = {"targets", "blocks", "goal_races", "exit_criteria", "goal_race", "sex"}
    for model in _all_models():
        assert not set(model.model_fields) & banned, model.__name__


def test_the_markers_never_reach_a_json_schema():
    for model in _all_models():
        text = str(model.model_json_schema())
        assert "Reader" not in text and "Prose" not in text, model.__name__
    assert "Reader" not in str(pi._ITEM_ADAPTER.json_schema())


def test_every_field_is_a_text_or_typed_with_a_reader():
    # The harness check holds the readers to code; this holds the formats to carrying markers at all.
    for model in _all_models():
        for name, info in model.model_fields.items():
            readers = [m for m in info.metadata if isinstance(m, pi.Reader)]
            prose = [m for m in info.metadata if isinstance(m, pi.Prose)]
            assert bool(readers) != bool(prose), f"{model.__name__}.{name}"


# ── strictness ───────────────────────────────────────────────────────────────


def test_hours_refuse_nan_and_infinity():
    for value in (float("nan"), float("inf")):
        _refused("week", hours={"min": 1, "max": value})
        _refused("week", hours={"min": value, "max": 9})


def test_a_target_time_is_whole_seconds_on_an_event_alone():
    """A goal's, planned or over: what the athlete aimed at stays beside the time they did."""
    assert _item("goal", target_time_s=5_700).target_time_s == 5_700
    assert _item("goal", status="done", target_time_s=5_700, official_time_s=5_712).target_time_s == 5_700
    for value in (True, "5700", 5_700.0, 0, -60):
        _refused("goal", target_time_s=value)


def test_an_official_time_is_an_integer_not_a_boolean():
    _refused("goal", status="done", official_time_s=True)
    _refused("goal", status="done", official_time_s="2403")


def test_a_day_is_never_a_number():
    for kind, field in [("goal", "on"), ("fact", "said_on"), ("rule", "review_on"), ("episode", "onset"),
                        ("hypothesis", "check_on"), ("ask", "due_on")]:
        _refused(kind, **{field: 20261206})
        _refused(kind, **{field: 1_764_979_200})  # a midnight timestamp, which lax Pydantic reads as a day
        _refused(kind, **{field: 1.5})
    assert _item("goal", on=date(2026, 12, 6)).on == date(2026, 12, 6)


def test_a_day_is_never_a_digit_string_or_a_short_form():
    for kind, field in [("goal", "on"), ("schedule", "starts_on"), ("fact", "said_on"), ("rule", "review_on"),
                        ("hypothesis", "check_on"), ("ask", "due_on"), ("episode", "next_check_on"), ("review", "on")]:
        for written in ("1764547200", "0", "20261206", "2026-1-5", "2026-12-01T00:00:00"):
            _refused(kind, **{field: written})
        assert getattr(_item(kind, **{field: "2026-12-01"}), field) == date(2026, 12, 1)
    # An episode's onset is a day or a short text, so a digit string is its text.
    assert _item("episode", onset="1764547200").onset == "1764547200"


def test_an_empty_onset_or_activity_key_is_refused():
    _refused("episode", onset="")
    _refused("goal", activity_key="")
    _refused("goal", measures=[{"measure": "race_time", "activity_key": ""}])


# ── the discriminators and a dump ────────────────────────────────────────────


def test_kind_and_measure_are_required():
    with pytest.raises(ValidationError):
        pi.parse_item({k: v for k, v in MINIMAL["note"].items() if k != "kind"})
    with pytest.raises(ValidationError):
        pi.ITEM_FORMATS["note"].model_validate({k: v for k, v in MINIMAL["note"].items() if k != "kind"})
    _refused("goal", measures=[{"anchor": "ftp"}])


@pytest.mark.parametrize("kind", list(MINIMAL))
def test_a_dump_without_defaults_parses_back(kind):
    extra = {"goal": {"measures": [{"measure": "load_model"}, {"measure": "w_per_kg", "anchor": "ftp"}]}}
    item = _item(kind, **extra.get(kind, {}))
    dumped = item.model_dump(mode="json", exclude_defaults=True)
    assert dumped["kind"] == kind
    assert pi.parse_item(dumped) == item


# ── YAML ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", list(MINIMAL))
def test_every_example_reads_from_hand_written_yaml(kind):
    from tests.traen.plan_items.examples import YAML_EXAMPLES, YAML_OVERRIDES

    loaded = pi.load_item_yaml(YAML_EXAMPLES[kind])
    assert pi.measure_faults(loaded) == []
    assert pi.parse_item(loaded) == _item(kind, **YAML_OVERRIDES.get(kind, {}))


def test_the_item_loader_keeps_yaml_11_words_as_strings():
    import yaml

    text = "on: 2026-12-06\nrole: off\nother: [yes, no, On, OFF]\nflags: [true, false, True, FALSE]\n"
    assert pi.load_item_yaml(text) == {
        "on": "2026-12-06", "role": "off", "other": ["yes", "no", "On", "OFF"],
        "flags": [True, False, True, False],
    }
    # The stock loader, which the item loader must not change, reads them as booleans.
    assert yaml.safe_load(text)[True] == date(2026, 12, 6) and yaml.safe_load("role: off")["role"] is False


def test_a_repeated_key_is_refused_so_no_measure_hides():
    import yaml

    text = (
        "kind: goal\nstatus: planned\ntitle: Autumn 10k\non: 2026-12-06\npriority: A\n"
        "target: under 40 min\nrole: the season's A race\n"
        "measures:\n  - measure: acwr\nmeasures:\n  - measure: load_model\n"
    )
    with pytest.raises(yaml.constructor.ConstructorError, match="found duplicate key 'measures'"):
        pi.load_item_yaml(text)
    # The stock loader keeps the last, and the excluded measure is gone before any scan.
    assert pi.measure_faults(yaml.safe_load(text)) == []


def test_the_item_and_plan_loaders_share_the_duplicate_key_rule():
    import yaml

    from traen.plan.file_io import PlanYamlLoader
    from traen.schemas.yaml_keys import InputLoader

    assert issubclass(pi.ItemYamlLoader, InputLoader) and issubclass(PlanYamlLoader, InputLoader)
    for text in ("a: 1\na: 2\n", "x:\n  b: 1\n  b: 2\n"):
        for loader in (pi.ItemYamlLoader, PlanYamlLoader):
            with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
                yaml.load(text, Loader=loader)  # noqa: S506 - SafeLoader subclasses
    merged = "base: &b {a: 1, c: 3}\nthis:\n  <<: *b\n  a: 2\n"
    for loader in (pi.ItemYamlLoader, PlanYamlLoader):
        with pytest.raises(yaml.composer.ComposerError, match="anchors, aliases and merge keys"):
            yaml.load(merged, Loader=loader)  # noqa: S506


def test_the_item_loader_keeps_base_60_and_dates_as_written():
    loaded = pi.load_item_yaml(
        "target: 39:59\nintent: 2026-12-01\nwhen: 2026-12-01 10:00:00\n"
        "n: 12\nhex: 0x1F\nf: 1.5\nneg: -3\ninf: .inf\n"
    )
    assert loaded["target"] == "39:59" and loaded["intent"] == "2026-12-01"
    assert loaded["when"] == "2026-12-01 10:00:00"
    assert (loaded["n"], loaded["hex"], loaded["f"], loaded["neg"]) == (12, 31, 1.5, -3)
    assert loaded["inf"] == float("inf")
    goal = pi.parse_item(pi.load_item_yaml(
        "kind: goal\nstatus: planned\ntitle: Autumn 10k\non: 2026-12-06\npriority: A\n"
        "target: 39:59\nrole: 2026-12-01\n"
    ))
    assert (goal.target, goal.role, goal.on) == ("39:59", "2026-12-01", date(2026, 12, 6))


def test_a_numeric_activity_id_is_kept_as_its_digits():
    measures = (
        "measures:\n"
        "  - {measure: race_time, activity_key: 21234567890}\n"
        "  - {measure: test_result, protocol: ftp_20min, activity_key: 21234567890}\n"
        "  - {measure: test_result, protocol: cp_multi_trial, activity_keys: [21234567890, 0123]}\n"
        "  - {measure: session_rpe, activity_key: 0123}\n"
    )
    goal = pi.parse_item(pi.load_item_yaml(
        "kind: goal\nstatus: planned\ntitle: Autumn 10k\non: 2026-12-06\npriority: A\n"
        "target: under 40 min\nrole: an A race\nactivity_key: 21234567890\n" + measures
    ))
    assert goal.activity_key == "21234567890"
    race, single, battery, rpe = goal.measures
    assert race.activity_key == single.activity_key == "21234567890"
    assert battery.activity_keys == ["21234567890", "0123"]
    assert rpe.activity_key == "0123"
    assert pi.load_item_yaml("a: 0123\nb: 0\nc: 0x1F\n") == {"a": "0123", "b": 0, "c": 31}
    _refused("goal", activity_key=True)
