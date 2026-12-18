"""The effective intensity: read by the spacing rules, the counts and key identity, and
derived at every write (session stimulus W1b; decisions D1 and D7).

``session_intensity`` classified hard / quality / easy from ``workout_type`` alone, so a
session labelled ``mixed``, ``fartlek`` or ``easy`` counted as easy whatever it contained
(the alignment doc's P1). The effective intensity is the stricter of the label's word and
the structure's (the prescription analysis, W1a). Every plan write derives it into
``general_info.effective_intensity`` against the write's one anchor read, the audit derives
it for a draft, and the spacing rules, the quality and VO2max counts and ``is_key_session``
read it. It only adds: a declared sweet spot that reads sweet spot stays quality (#227).

A caller never authors it (refused), and the round-trip reads leave it out. (The one-time
backfill that derived it onto stored sessions ran, and went in the 2026-10 cleanup.)
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import time_machine

from tests.traen.analytics.prescription.builders import (
    cooldown,
    rep,
    rest,
    seg,
    session,
    session_dict,
    warmup,
    week_text,
)
from tests.traen.audit_yaml import strength_session, week_yaml
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.plan_rows import parse_week_text
from tests.traen.plan_seed import seed_session, seed_week
from traen.analytics.executed_sessions import executed_session_ids_in
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.prescription.derive import derive_week, derived_intensity
from traen.analytics.zones_view import anchor_reader
from traen.coach.write import PlanWriteError, put_sessions, revert
from traen.db.scoped import get_plan_session
from traen.db.session import get_engine, open_session
from traen.plan.session_read import dated_session_document
from traen.plan.validation import effective_intensity, is_hard_session, session_intensity
from traen.schemas.plan_sessions import SessionPut
from traen.schemas.plan_vocabulary import is_key_session, key_session_reasons

ISO = "2026-W28"


# ── the sessions ──────────────────────────────────────────────────────────────
#
# Each classifies on the band reader's own rules (reps long enough to read a band), so
# none depends on the plan side's short-work reading.


def _threshold_ride(label: str = "endurance", **kw) -> dict:
    """4 x 8 min at FTP: class threshold, hard by structure whatever its label."""
    return session_dict("bike", label, warmup(), rep(4, seg(min_=8, pct=100), rest(min_=4)), cooldown(), **kw)


def _sweet_spot(**kw) -> dict:
    """3 x 12 min at 90 % FTP, declared sweet spot: it reads threshold, and stays quality (#227)."""
    return session_dict("bike", "sweet_spot", warmup(), rep(3, seg(min_=12, pct=90), rest(min_=4)), cooldown(), **kw)


def _vo2_ride(label: str = "mixed", **kw) -> dict:
    """5 x 4 min at 115 % FTP: class vo2max."""
    return session_dict("bike", label, warmup(), rep(5, seg(min_=4, pct=115), rest(min_=4)), cooldown(), **kw)


def _threshold_run(label: str = "fartlek", **kw) -> dict:
    """3 x 10 min at threshold pace: class threshold (percent reps need no anchor)."""
    return session_dict("run", label, warmup(), rep(3, seg(min_=10, pct=100), rest(min_=3)), cooldown(), **kw)


def _threshold_swim(label: str = "aerobic_endurance", **kw) -> dict:
    """5 x 6 min at CSS: class threshold."""
    return session_dict(
        "swim", label, seg(m=400, pct=80, intent="warmup"), rep(5, seg(min_=6, pct=100), rest(sec=30)),
        seg(m=200, pct=80, intent="cooldown"), **kw,
    )


def _easy_ride(**kw) -> dict:
    return session_dict("bike", "endurance", seg(min_=120, pct=65), **kw)


def _distance_run(**kw) -> dict:
    """3 x 3 000 m at threshold pace, labelled easy: hard by structure only when the pace
    anchor times the reps. Without it the reps cannot be read, and the label stands."""
    return session_dict("run", "easy", warmup(), rep(3, seg(m=3000, pct=100), rest(min_=3)), cooldown(), **kw)


def _week(*sessions: dict, structure: str | None = None):
    return parse_week_text(week_text(*sessions, structure=structure))


def _published_report(week, prev_week=None, profile: dict | None = None):
    """The published audit (``plan_audit``) of ``week`` as a draft, ``prev_week`` on record."""
    return dated_audit(week, evidence_date=dt.date(2026, 7, 1), prev_week=prev_week, profile=profile)


def _published(week, prev_week=None, profile: dict | None = None):
    """The published audit's one week: its numbers and its flags."""
    return audited_week(_published_report(week, prev_week, profile))


# ── the derived value ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("spec", "profile", "value"), [
    (_threshold_ride(), {}, "hard"),  # labelled endurance, hard by structure
    (_threshold_run(), {}, "hard"),  # labelled fartlek (P1: counted easy before)
    (_threshold_swim(), {}, "hard"),
    (_vo2_ride(), {}, "hard"),
    (_sweet_spot(), {}, "quality"),  # #227: reads threshold, stays quality
    (_easy_ride(), {}, "easy"),
    (_threshold_ride("threshold"), {}, "hard"),
    (_distance_run(), {"threshold_speed": 4.0}, "hard"),
    (_distance_run(), {}, "easy"),  # the reps cannot be timed: the label stands
])
def test_the_derived_value_is_the_stricter_of_label_and_structure(spec, profile, value):
    parsed = parse_week_text(week_text(spec)).sessions[0]
    assert derived_intensity(parsed, profile, {}) == value


def test_strength_carries_no_field():
    week = parse_week_text(week_yaml(ISO, [strength_session(day="mon", minutes=40, workout_type="lower",
                                                            sid="s_eff0000001")]))
    assert derived_intensity(week.sessions[0], {}, {}) is None
    assert derive_week(week, {}, {}).sessions[0] == week.sessions[0]


def test_the_label_classifier_stays_the_labels_and_the_effective_one_reads_the_field():
    """``session_intensity`` stays the label's word (the analysis and a week's drift read
    it); ``effective_intensity`` reads the derived field, and the label without one."""
    plain = session("bike", "endurance", warmup(), rep(4, seg(min_=8, pct=100), rest(min_=4)), cooldown())
    derived = derive_week(_week(_threshold_ride()), {}, {}).sessions[0]
    assert session_intensity(plain) == effective_intensity(plain) == "easy"
    assert session_intensity(derived) == "easy" and effective_intensity(derived) == "hard"


# ── [W1b] spacing, the counts and key identity read the effective intensity ────


def test_the_published_audits_spacing_reads_the_effective_intensity_of_a_draft():
    """The same draft through ``plan_audit``: both runs are its spacing's hard sessions, on
    consecutive days (it serves the numbers, not the doctrine's flag on them)."""
    report = _published(_week(_threshold_run(sid="s_eff0000003", day="tue"),
                              _threshold_run("threshold", sid="s_eff0000004", day="wed")))
    hard = [(h.session_id, h.date) for h in report.spacing.hard_sessions]
    assert hard == [("s_eff0000003", dt.date(2026, 7, 7)), ("s_eff0000004", dt.date(2026, 7, 8))]
    assert report.recovery.hard_count_by_sport == {"run": 2}


def test_the_published_audits_seam_reads_the_previous_weeks_effective_intensity():
    """The endurance-labelled threshold ride on the Sunday before is hard by its derived
    intensity, so the published audit's spacing carries it across the seam."""
    prev = parse_week_text(week_text(_threshold_ride(sid="s_eff0000005", day="sun"), iso_week="2026-W27"))
    report = _published(_week(_threshold_ride("threshold", sid="s_eff0000006", day="mon")), prev_week=prev)
    hard = [(h.session_id, h.date, h.from_previous_week) for h in report.spacing.hard_sessions]
    assert hard == [("s_eff0000005", dt.date(2026, 7, 5), True), ("s_eff0000006", dt.date(2026, 7, 6), False)]


def test_the_published_quality_count_reads_the_effective_intensity():
    """The same three rides through ``plan_audit``: its recovery counts three quality and
    three hard bike sessions (it serves the counts, not the doctrine's cap on them)."""
    report = _published(_week(_threshold_ride(sid="s_eff0000011", day="mon"),
                              _threshold_ride(sid="s_eff0000012", day="wed"),
                              _threshold_ride("threshold", sid="s_eff0000013", day="fri")))
    assert (report.recovery.quality_count_total, report.recovery.quality_count_by_sport) == (3, {"bike": 3})
    assert (report.recovery.hard_count_total, report.recovery.hard_count_by_sport) == (3, {"bike": 3})


def test_a_computed_vo2max_counts_as_a_vo2max_session_in_the_published_audit():
    week = _week(_vo2_ride("vo2max", sid="s_eff0000021", day="mon"),
                 _vo2_ride(sid="s_eff0000022", day="wed"), _vo2_ride(sid="s_eff0000023", day="fri"))
    report = _published(week)
    assert report.recovery.vo2_count_total == 3
    assert {r.session_id: r.computed for r in report.prescription.sessions} == dict.fromkeys(
        ("s_eff0000021", "s_eff0000022", "s_eff0000023"), "vo2max",
    )


def test_the_sweet_spot_rule_227_holds_in_the_published_audit():
    """Counted as quality, never hard: the threshold ride is the week's one hard session,
    and the sweet spot's row names no key reason."""
    report = _published(_week(_sweet_spot(sid="s_eff0000031", day="tue"),
                              _threshold_ride("threshold", sid="s_eff0000032", day="wed")))
    assert report.recovery.quality_count_by_sport == {"bike": 2} and report.recovery.hard_count_by_sport == {"bike": 1}
    assert [h.session_id for h in report.spacing.hard_sessions] == ["s_eff0000032"]
    assert next(r for r in report.prescription.sessions if r.session_id == "s_eff0000031").key is None


@pytest.mark.parametrize(("sport", "info", "key"), [
    # D1: a structure the analysis reads as hard makes a session key...
    ("run", {"workout_type": "fartlek", "difficulty": 5, "effective_intensity": "hard"}, True),
    ("bike", {"workout_type": "endurance", "difficulty": 4, "effective_intensity": "hard"}, True),
    ("swim", {"workout_type": "aerobic_endurance", "difficulty": 4, "effective_intensity": "hard"}, True),
    # ... and only adds: a hard label stays key whatever the field says,
    ("bike", {"workout_type": "threshold", "difficulty": 5, "effective_intensity": "easy"}, True),
    # a sweet spot that stays quality is not key by intensity (#227),
    ("bike", {"workout_type": "sweet_spot", "difficulty": 6, "effective_intensity": "quality"}, False),
    # and a session without the field reads its label alone.
    ("run", {"workout_type": "fartlek", "difficulty": 5}, False),
    ("run", {"workout_type": "fartlek", "difficulty": 5, "effective_intensity": "easy"}, False),
])
def test_key_identity_reads_the_derived_field_additively(sport, info, key):
    assert is_key_session(sport, info) is key


def test_the_draft_audit_lists_every_key_session_and_why():
    """D1: before the put, the author sees the session its structure makes key."""
    week = parse_week_text(week_text(
        _threshold_run(sid="s_eff0000041", day="tue"),
        _threshold_ride("threshold", sid="s_eff0000042", day="thu"),
        session_dict("run", "long", seg(min_=90, pct=80), sid="s_eff0000043", day="sun", difficulty=7),
        _easy_ride(sid="s_eff0000044", day="sat"),
    ))
    extra = parse_week_text(week_yaml(ISO, [strength_session(day="mon", minutes=40, workout_type="lower",
                                                             sid="s_eff0000045")])).sessions[0]
    extra = extra.model_copy(update={"prescription": extra.prescription.model_copy(update={
        "general_info": extra.prescription.general_info.model_copy(update={"difficulty": 8})})})
    report = _published(week.model_copy(update={"sessions": [*week.sessions, extra]}))
    assert {r.session_id: r.key for r in report.prescription.sessions} == {
        "s_eff0000041": "hard by structure: class threshold",
        "s_eff0000042": "hard type threshold",
        "s_eff0000043": "difficulty 7",
        "s_eff0000044": None,
    }
    [strength] = report.prescription.other_key_sessions
    assert (strength.session_id, strength.why) == ("s_eff0000045", "difficulty 8")
    assert _published(week).prescription.other_key_sessions is None
    assert key_session_reasons("run", {"workout_type": "test", "difficulty": 3, "key_session": "FTP"}) == [
        "linked 'FTP'", "test",
    ]


def test_a_draft_that_writes_the_field_shows_the_refusal_as_a_blocker():
    authored = _threshold_ride(sid="s_eff0000051")
    authored["prescription"]["general_info"]["effective_intensity"] = "easy"
    report = _published_report(parse_week_text(week_text(authored)))
    [blocker] = [b for b in report.submission_blockers if b.code == "EFFECTIVE_INTENSITY_AUTHORED"]
    assert blocker.session_id == "s_eff0000051" and "never takes from the author" in blocker.message
    # The field a write derives, on record, is the store's by right: no refusal.
    stored = dated_audit(parse_week_text(week_text(authored)), evidence_date=dt.date(2026, 7, 1), drafted=False)
    assert not [b for b in stored.submission_blockers if b.code == "EFFECTIVE_INTENSITY_AUTHORED"]


# ── [W1b] derived at every write ──────────────────────────────────────────────


def _stored_general(session_id: str) -> dict:
    with open_session() as s:
        return dict(get_plan_session(s, session_id).prescription["general_info"])


def _write_week(*sessions: dict, reader=None, iso_week: str = ISO) -> dict:
    return seed_week(week_text(*sessions, iso_week=iso_week), author="test", reason="add", read_anchors=reader)


#: A day before 2026-W28 begins: a revert has no past/done override (WP29 step 6c), so one
#: restoring a session of that week runs while the week is still ahead.
BEFORE_ISO = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.timezone.utc)


def _revert(session_id: str) -> None:
    engine = get_engine()
    with time_machine.travel(BEFORE_ISO, tick=False):
        revert(engine, session_id, to_revision=1, author="test", reason="undo",
               read_anchors=anchor_reader(engine), read_executed=executed_session_ids_in)


def test_every_write_stores_the_field_and_validation_reads_it():
    _write_week(
        _threshold_ride(sid="s_effw000001", day="tue", title="Z2 ride"),
        _threshold_ride("threshold", sid="s_effw000002", day="wed"),
        _sweet_spot(sid="s_effw000003", day="fri"),
        _easy_ride(sid="s_effw000004", day="sat"),
    )
    assert _stored_general("s_effw000001")["effective_intensity"] == "hard"
    assert _stored_general("s_effw000002")["effective_intensity"] == "hard"
    assert _stored_general("s_effw000003")["effective_intensity"] == "quality"
    assert _stored_general("s_effw000004")["effective_intensity"] == "easy"
    # The hard-day reader reads the stored field: the Z2-labelled ride is hard by its structure.
    from tests.traen.plan_seed import stored_week

    z2 = next(x for x in stored_week(ISO).sessions if x.id == "s_effw000001")
    assert session_intensity(z2) == "easy" and is_hard_session(z2)
    # Strength carries none.
    seed_week(week_yaml("2026-W29", [strength_session(day="mon", minutes=40, workout_type="lower",
                                                      sid="s_effw000005")]), author="test", reason="add")
    assert "effective_intensity" not in _stored_general("s_effw000005")


def test_a_one_session_write_and_a_revert_derive_it_too():
    _write_week(_easy_ride(sid="s_effw000011", day="tue"))
    assert _stored_general("s_effw000011")["effective_intensity"] == "easy"
    seed_session(json.dumps(_threshold_ride(sid="s_effw000011", day="tue")), author="test", reason="harder")
    assert _stored_general("s_effw000011")["effective_intensity"] == "hard"
    _revert("s_effw000011")
    assert _stored_general("s_effw000011")["effective_intensity"] == "easy"


def test_the_minutes_and_the_intensity_come_from_one_anchor_read():
    """Condition (b) of the design session's W3e ruling: one read per write, and the
    intensity uses what it returned. The distance reps are timed by the pace it returns."""
    calls: list[int] = []

    def reader():
        calls.append(1)
        return AnchorSnapshot.from_values({"threshold_speed": 4.0})

    _write_week(_distance_run(sid="s_effw000021", day="tue", minutes=60),
                _threshold_ride(sid="s_effw000022", day="thu"), reader=reader)
    assert calls == [1]
    stored = _stored_general("s_effw000021")
    assert stored["effective_intensity"] == "hard"
    assert stored["estimated_duration_minutes"] != 60  # derived against the same pace


def test_a_failed_anchor_read_leaves_the_label_standing_for_bouts_that_need_the_anchor():
    """The design session's rule: the structure's word is unknown for the reps the pace
    must time, so the label decides and the key rule adds nothing; the write lands.
    Percent reps need no anchor, so they still read hard."""

    def failing():
        raise RuntimeError("the selection pipeline raised")

    result = _write_week(_distance_run(sid="s_effw000031", day="tue", minutes=60),
                         _threshold_ride(sid="s_effw000032", day="thu"), reader=failing)
    assert result["anchor_read_failed"] == "RuntimeError"
    distance = _stored_general("s_effw000031")
    assert distance["effective_intensity"] == "easy" and not is_key_session("run", distance)
    assert _stored_general("s_effw000032")["effective_intensity"] == "hard"


def test_a_session_with_no_work_lap_is_written():
    """A threshold ride whose main block its author typed warmup: the band reader reads the
    whole stream, and the write lands with the label's hard (its structure reads endurance).
    Before the phase 3 review's P3-01, the analysis raised and the write was refused."""
    _write_week(session_dict(
        "bike", "threshold", warmup(15, pct=60), seg(min_=40, pct=70, intent="warmup"), cooldown(10, pct=55),
        sid="s_effw000061", day="tue",
    ))
    assert _stored_general("s_effw000061")["effective_intensity"] == "hard"


def test_an_analysis_that_raises_never_refuses_the_write(monkeypatch):
    """A derived value never costs the write: an analysis that raises stores no field, so
    the label's word stands, on a put and on a revert (whose revision's value is not
    today's). The phase 3 review, P3-01."""
    import traen.coach.derived as derived

    _write_week(_threshold_ride(sid="s_effw000071", day="tue"))
    assert _stored_general("s_effw000071")["effective_intensity"] == "hard"

    def boom(*args, **kwargs):
        raise RuntimeError("an analysis defect")

    monkeypatch.setattr(derived, "derived_intensity", boom)
    seed_session(json.dumps(_easy_ride(sid="s_effw000071", day="tue")), author="test", reason="easier")
    assert "effective_intensity" not in _stored_general("s_effw000071")
    _revert("s_effw000071")
    stored = _stored_general("s_effw000071")
    assert "effective_intensity" not in stored and stored["workout_type"] == "endurance"
    assert not is_key_session("bike", stored)  # the label's word: an endurance ride is not key


def test_a_caller_supplied_value_is_refused_and_nothing_is_written():
    authored = _easy_ride(sid="s_effw000041", day="tue")
    authored["prescription"]["general_info"]["effective_intensity"] = "hard"
    with pytest.raises(PlanWriteError, match="put_sessions refused: EFFECTIVE_INTENSITY_AUTHORED.*s_effw000041"):
        _write_week(authored)
    with open_session() as s:
        assert get_plan_session(s, "s_effw000041") is None
    _write_week(_easy_ride(sid="s_effw000042", day="tue"))
    again = _easy_ride(sid="s_effw000042", day="tue")
    again["prescription"]["general_info"]["effective_intensity"] = "easy"
    with pytest.raises(PlanWriteError, match="put_sessions refused"):
        seed_session(json.dumps(again), author="test", reason="edit")


def test_the_round_trip_read_leaves_it_out_and_a_verbatim_resubmission_changes_nothing():
    _write_week(_threshold_ride(sid="s_effw000051", day="tue"), _easy_ride(sid="s_effw000052", day="thu"))
    engine = get_engine()
    documents = [dated_session_document(engine, sid) for sid in ("s_effw000051", "s_effw000052")]
    assert all("effective_intensity" not in d.session_yaml for d in documents)
    result = put_sessions(
        engine, [SessionPut(session_yaml=d.session_yaml, base_revision=d.base_revision) for d in documents], (),
        author="test", reason="resubmit", read_anchors=anchor_reader(engine),
        read_executed=executed_session_ids_in, allow_past_or_done=True,
    )
    assert result.changed is False
    assert _stored_general("s_effw000051")["effective_intensity"] == "hard"


# ── only clean minutes bind, and hard work authored by RPE is hard ─────────────
#
# A table change alone turned 14 RPE-authored aerobic swims into key sessions on
# production. RPE-resolved minutes rest on population tables (about +-2 points, V-B4) and
# move with conventions, so the structure's READING counts only on a CLEAN resolution, the
# mismatch flag's own evidence bar; an approximate session's row still shows what its RPE
# reads. The author's own rating is another matter (WORKLOG D255, E-S247): work authored at
# RPE 7 or more on 10 min or more makes an approximate session hard. Below 7 the label's word
# stands, which keeps those aerobic swims easy.


def _rpe_vo2_run(label: str = "easy", rpe: int = 10, **kw) -> dict:
    """6 x 4 min at RPE ``rpe`` (10) in a 49-min run: approximate (24 min from the RPE)."""
    return session_dict("run", label, warmup(15), rep(6, seg(min_=4, rpe=rpe), rest(min_=2)), cooldown(10), **kw)


def _rpe_vo2_ride(label: str = "mixed", **kw) -> dict:
    """5 x 4 min at RPE 7: approximate, reading vo2max."""
    return session_dict("bike", label, warmup(), rep(5, seg(min_=4, rpe=7), rest(min_=4)), cooldown(), **kw)


def test_an_approximate_session_is_hard_by_its_authored_rpe_and_its_reading_binds_nothing():
    """6 x 4 min at RPE 10 under an easy label: 24 min of work authored at 7 or more, so hard by
    structure (it was pinned easy by label before D255). Its vo2max reading still binds nothing."""
    from traen.analytics.prescription.analysis import analyse_session

    parsed = parse_week_text(week_text(_rpe_vo2_run())).sessions[0]
    a = analyse_session(parsed, {"threshold_speed": 4.0}, {})
    assert a.resolution == "approximate" and not a.structure_counts
    # The RPE reading still shows, for information ...
    assert a.computed_class == "vo2max" and a.label_minutes.get("vo2max") == pytest.approx(24.0)
    assert [w.source for w in a.work] == ["rpe"]
    # ... and the author's rating makes it hard.
    assert (a.structure_hard, a.structure_hard_reason) == (True, "24 min of work authored at RPE 7 or more")
    assert (a.effective_intensity, a.effective_by) == ("hard", "structure")
    assert derived_intensity(parsed, {"threshold_speed": 4.0}, {}) == "hard"


def test_an_approximate_session_is_key_by_its_authored_rpe_and_not_below_7():
    """The same run at RPE 10 is key, hard by structure; at RPE 6 its label's word stands."""
    week = _week(
        _rpe_vo2_run(sid="s_eff0000061", day="tue"), _rpe_vo2_run(rpe=6, sid="s_eff0000063", day="wed"),
        _threshold_run(sid="s_eff0000062", day="thu"),
    )
    derived = derive_week(week, {"threshold_speed": 4.0}, {})
    rpe_run, rpe6_run, clean_run = (s.prescription.general_info for s in derived.sessions)
    assert rpe_run.effective_intensity == "hard" and is_key_session("run", rpe_run.model_dump())
    assert rpe6_run.effective_intensity == "easy" and not is_key_session("run", rpe6_run.model_dump())
    assert clean_run.effective_intensity == "hard" and is_key_session("run", clean_run.model_dump())
    rows = {r.session_id: r for r in _published(week, profile={"threshold_speed": 4.0}).prescription.sessions}
    assert rows["s_eff0000061"].computed == "vo2max" and "hard by structure" in rows["s_eff0000061"].key
    assert rows["s_eff0000063"].key is None and rows["s_eff0000063"].effective == "easy by label"
    assert rows["s_eff0000062"].key and "hard by structure" in rows["s_eff0000062"].key


def test_an_approximate_vo2max_reading_counts_as_hard_and_never_as_vo2max_in_the_published_audit():
    """Three rides of 5 x 4 min at RPE 7 through ``plan_audit``: hard by their authored rating
    (20 min each, D255), spaced and counted as hard; read vo2max approximately, so no VO2max session."""
    week = _week(_rpe_vo2_ride(sid="s_eff0000071", day="mon"), _rpe_vo2_ride(sid="s_eff0000072", day="wed"),
                 _rpe_vo2_ride(sid="s_eff0000073", day="fri"))
    report = _published(week)
    assert {r.computed for r in report.prescription.sessions} == {"vo2max"}
    assert {r.resolution for r in report.prescription.sessions} == {"approximate"}
    assert report.recovery.vo2_count_total == 0
    assert report.recovery.hard_count_total == 3 and len(report.spacing.hard_sessions) == 3
