"""The short-work reading lives in the label check only (session stimulus W1a, as the
design session ruled on 2026-09-29).

The computed class is the band reader's, volume gate included: a session whose only work
is a few seconds of sprinting reads recovery or endurance on the plan exactly as the
executed classifier reads the same structure. So its class never makes it structure-hard,
hard or key, and planned against executed stays like for like (W1 item 6). The reading of
those reps (``short_work``) is its own field, and only the label check reads it: a doctrine
sprint session labelled sprint is compatible through it, and an easy label is never
flagged by it.
"""

from __future__ import annotations

import datetime as dt

import pytest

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
from tests.traen.analytics.prescription.doctrine_examples import EXAMPLES, PROFILE
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.plan_rows import parse_week_text
from traen.analytics.prescription import analyse_session
from traen.analytics.prescription.derive import derive_week, derived_intensity
from traen.schemas.plan_vocabulary import is_key_session
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import Output, detect_bouts
from traen.transformers.domain_classifier import classify_session
from traen.transformers.threshold_resolver import resolve_thresholds

#: The doctrine examples whose work is only a few seconds of sprinting: the band reader
#: reads them recovery or endurance, and the label check reads their reps.
SHORT_WORK_EXAMPLES = [
    e
    for e in EXAMPLES
    if e[0].startswith(
        (
            "CS anaerobic, classic 30 s SIT",
            "CS sprint, seated short-sprint block",
            "CS sprint, rolling peak-speed",
            "RS sprint, endurance-runner alactic microdose",
            "SW sprint speed",
        )
    )
]


def _strides(*, body_intent: str = "warmup") -> list[dict]:
    """An easy run with 6 x 20 s strides: 35 min easy, the strides at 1.15 of threshold
    speed with a minute's jog between, 5 min easy home."""
    return [
        seg(min_=35, pct=80, intent=body_intent, name="easy"),
        rep(6, seg(sec=20, pct=115), seg(sec=60, pct=70, intent="recovery", name="jog")),
        seg(min_=5, pct=78, intent="cooldown" if body_intent == "warmup" else body_intent, name="home"),
    ]


def _openers() -> list[dict]:
    """An endurance ride with 3 x 10 s openers at 1.80 of FTP, 3 min easy between."""
    return [
        warmup(50, pct=65),
        rep(3, seg(sec=10, pct=180), seg(min_=3, pct=55, intent="recovery", name="spin")),
        cooldown(10, pct=60),
    ]


class TestTheClassIsTheBandReaders:
    def test_every_doctrine_sprint_example_classifies_compatibly_through_the_label_check(self):
        assert len(SHORT_WORK_EXAMPLES) == 6
        for name, sport, workout_type, steps in SHORT_WORK_EXAMPLES:
            a = analyse_session(session(sport, workout_type, *steps), PROFILE, {})
            assert a.computed_class in ("recovery", "endurance"), name
            assert a.class_source in ("volume_gate", "bands"), name
            assert a.short_work in ("vo2max", "sprint"), name
            assert (a.resolution, a.check) == ("clean", "compatible"), (name, a.reason)
            assert a.reason == f"short work reads {a.short_work}", name

    @pytest.mark.parametrize("body_intent", ["warmup", "work"])
    def test_an_easy_run_with_strides_stays_easy_not_hard_not_key_and_unflagged(self, body_intent):
        s = session("run", "easy", *_strides(body_intent=body_intent))
        a = analyse_session(s, PROFILE, {})
        assert a.computed_class in ("recovery", "endurance")
        assert (a.check, a.structure_hard, a.effective_intensity) == ("compatible", False, "easy")
        # W1b's derived field and the key rule read it as easy.
        value = derived_intensity(s, PROFILE, {})
        assert value == "easy"
        info = s.prescription.model_dump()["general_info"]
        assert is_key_session("run", {**info, "effective_intensity": value}) is False

    def test_an_endurance_ride_with_openers_stays_easy_not_hard_not_key_and_unflagged(self):
        s = session("bike", "endurance", *_openers())
        a = analyse_session(s, PROFILE, {})
        assert a.computed_class in ("recovery", "endurance") and a.short_work == "sprint"
        assert (a.check, a.structure_hard, a.effective_intensity) == ("compatible", False, "easy")
        value = derived_intensity(s, PROFILE, {})
        assert value == "easy"
        info = s.prescription.model_dump()["general_info"]
        assert is_key_session("bike", {**info, "effective_intensity": value}) is False

    def test_in_a_week_they_raise_no_flag_and_no_key_session(self):
        """Strides on Monday, openers on Tuesday, a threshold ride on Wednesday: the easy
        sessions are neither flagged, nor spaced as hard, nor key."""
        week = parse_week_text(
            week_text(
                session_dict("run", "easy", *_strides(), sid="s_sw00000001", day="mon"),
                session_dict("bike", "endurance", *_openers(), sid="s_sw00000002", day="tue"),
                session_dict(
                    "bike", "threshold", warmup(), rep(3, seg(min_=12, pct=100), rest(min_=4)), cooldown(),
                    sid="s_sw00000003", day="wed",
                ),
            )
        )
        derived = derive_week(week, PROFILE, {})
        assert [s.prescription.general_info.effective_intensity for s in derived.sessions] == ["easy", "easy", "hard"]
        # The published audit (``plan_audit``): its flags, and the hard sessions its spacing
        # and recovery count, which is where an easy session read as hard would show.
        report = audited_week(dated_audit(week, evidence_date=dt.date(2026, 7, 1), profile=PROFILE))
        easy = {"s_sw00000001", "s_sw00000002"}
        # The long-run spike names the week's longest run whatever its intensity, so it is
        # not a reading of these sessions as hard.
        assert not [f.code for f in report.flags if easy & set(f.session_ids) and f.code != "LONG_RUN_SPIKE"]
        assert not [f for f in report.flags if f.code == "WORKOUT_TYPE_MISMATCH"]
        assert [h.session_id for h in report.spacing.hard_sessions] == ["s_sw00000003"]
        assert report.recovery.hard_count_by_sport == {"bike": 1}
        rows = {r.session_id: r for r in report.prescription.sessions}
        for sid in easy:
            assert (rows[sid].check, rows[sid].effective, rows[sid].key) == ("compatible", "easy by both", None)

    def test_an_easy_label_is_never_flagged_by_a_short_work_reading(self):
        """Never the other way round: every easy label of every sport, over sprint-only work."""
        cases = {
            "run": [("recovery", _strides()), ("easy", _strides())],
            "bike": [("recovery", _openers()), ("endurance", _openers())],
            "swim": [
                (
                    wt,
                    [seg(m=400, pct=80, intent="warmup"), rep(6, seg(m=25, pct=115), rest(sec=60)),
                     seg(m=200, pct=80, intent="cooldown")],
                )
                for wt in ("recovery", "aerobic_endurance")
            ],
        }
        for sport, rows in cases.items():
            for workout_type, steps in rows:
                a = analyse_session(session(sport, workout_type, *steps), PROFILE, {})
                assert a.short_work is not None, (sport, workout_type)
                assert a.check == "compatible", (sport, workout_type, a.reason)
                assert a.effective_intensity == "easy", (sport, workout_type)

    @pytest.mark.parametrize(
        ("sport", "workout_type", "steps"),
        [
            ("bike", wt, [warmup(20, pct=65), rep(4, seg(sec=40, pct=100), rest(min_=3)), cooldown(10, pct=60)])
            for wt in ("threshold", "sweet_spot", "over_under")
        ]
        + [(
            "swim", "threshold_css",
            [seg(m=400, pct=80, intent="warmup"), rep(6, seg(m=25, pct=100), rest(sec=60)),
             seg(m=200, pct=80, intent="cooldown")],
        )],
    )
    def test_seconds_of_threshold_work_get_no_reading_and_a_threshold_label_over_them_flags(
        self, sport, workout_type, steps
    ):
        """The design session named sprint and vo2max: work that can be legitimately a few
        seconds long. A threshold session never is (the skills' threshold doses run 20
        minutes and up), so 4 x 40 s at FTP under a threshold label is the contradiction the
        flag exists to show (the phase 3 review, P3-03)."""
        a = analyse_session(session(sport, workout_type, *steps), PROFILE, {})
        assert (a.computed_class, a.short_work, a.check) == ("recovery", None, "mismatch"), a.reason
        assert "too little to read a band, so it reads recovery" in a.reason

    def test_a_short_work_reading_outside_the_labels_set_still_flags(self):
        """A bike vo2max label over 6 x 8 s sprints: the reading is sprint, which the vo2max
        row does not list, so the class check stands and flags."""
        s = session("bike", "vo2max", warmup(), rep(6, seg(sec=8, pct=200), rest(min_=3)), cooldown())
        a = analyse_session(s, PROFILE, {})
        assert a.short_work == "sprint" and a.check == "mismatch"


def _executed_class(steps_with_laps: list[tuple[int, float, str]], sport: str, anchor: float, tss: float) -> str:
    """The executed classifier's rules over the same structure, as a device file would
    carry it: an absolute per-second stream with one manual lap per bout."""
    key = {"bike": ("bike", "ftp"), "run": ("run", "threshold_speed")}[sport]
    thresholds = resolve_thresholds(key[0], {key[1]: anchor})
    stream: list[float] = []
    splits: list[SplitResult] = []
    for seconds, fraction, lap in steps_with_laps:
        splits.append(SplitResult(
            split_order=len(splits), duration_seconds=seconds, split_type=lap, lap_trigger="manual",
            stream_offset_s=len(stream),
        ))
        stream.extend([fraction * anchor] * seconds)
    result = detect_bouts(stream, thresholds, output=Output(stream, thresholds.metric), pressed=splits)
    return classify_session(result, total_duration_s=len(stream), load_score=tss).primary


class TestPlannedAgainstExecuted:
    def test_the_openers_ride_reads_as_the_executed_classifier_reads_it(self):
        a = analyse_session(session("bike", "endurance", *_openers()), PROFILE, {})
        laps = [(3000, 0.65, "warmup")]
        for _ in range(3):
            laps += [(10, 1.80, "work"), (180, 0.55, "recovery")]
        laps += [(600, 0.60, "cooldown")]
        assert _executed_class(laps, "bike", 250.0, a.tss) == a.computed_class

    def test_the_strides_run_reads_as_the_executed_classifier_reads_it(self):
        a = analyse_session(session("run", "easy", *_strides()), PROFILE, {})
        laps = [(2100, 0.80, "warmup")]
        for _ in range(6):
            laps += [(20, 1.15, "work"), (60, 0.70, "recovery")]
        laps += [(300, 0.78, "cooldown")]
        assert _executed_class(laps, "run", 4.0, a.tss) == a.computed_class

    def test_a_doctrine_sprint_session_reads_as_the_executed_classifier_reads_it(self):
        """RS 6 x 10 s at 1.40 of threshold speed, 3 min between (the jog at 0.70)."""
        steps = [
            warmup(15, pct=78),
            rep(6, seg(sec=10, pct=140), seg(min_=3, pct=70, intent="recovery", name="jog")),
            cooldown(10, pct=75),
        ]
        a = analyse_session(session("run", "speed", *steps), PROFILE, {})
        assert a.short_work == "sprint" and a.check == "compatible"
        laps = [(900, 0.78, "warmup")]
        for _ in range(6):
            laps += [(10, 1.40, "work"), (180, 0.70, "recovery")]
        laps += [(600, 0.75, "cooldown")]
        assert _executed_class(laps, "run", 4.0, a.tss) == a.computed_class
