"""The prescription analysis (session stimulus W1a): the render, the resolution, the label
check with its fallback budget and seams, and the effective intensity."""

from __future__ import annotations

import pytest

from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session, warmup
from traen.analytics.prescription import analyse_session
from traen.swim_load import swim_load
from traen.transformers import bout_detector

NO_ANCHORS: dict = {}
PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "css": 1.0}


def _tempo_thursday():
    """The doc's example: a run labelled tempo whose reps sit at 1.05-1.10 of threshold."""
    return session(
        "run",
        "tempo",
        warmup(15),
        rep(6, seg(min_=3, pct=107), rest(min_=2)),
        cooldown(10),
        title="Tempo Thursday",
        day="thu",
    )


class TestTheReadout:
    def test_minutes_per_domain_and_label_band_and_the_shares(self):
        a = analyse_session(
            session(
                "bike",
                "threshold",
                warmup(20, pct=60),
                rep(3, seg(min_=10, pct=100), rest(min_=5)),
                cooldown(10, pct=50),
            ),
            PROFILE,
            {},
        )
        assert a.minutes == pytest.approx(75.0)
        assert a.domain_minutes == {"low": 45.0, "mid": 30.0}
        assert a.label_minutes == {"endurance": 45.0, "threshold": 30.0}
        assert a.shares == {"low": 0.6, "mid": 0.4}
        assert a.work_minutes == pytest.approx(30.0)
        [work] = a.work
        assert (work.count, work.seconds, work.fraction, work.of, work.label, work.recovery_seconds) == (
            3,
            600.0,
            1.0,
            "ftp",
            "threshold",
            300.0,
        )
        assert a.computed_class == "threshold" and a.class_source == "bands"

    def test_percent_and_zone_render_without_an_anchor(self):
        """P6a's fact on the plan side: a fraction needs no anchor value."""
        a = analyse_session(_tempo_thursday(), NO_ANCHORS, {})
        assert a.resolution == "clean"
        assert a.computed_class == "vo2max"
        z = analyse_session(
            session("run", "threshold", warmup(), rep(4, seg(min_=8, zone="Z4"), rest(min_=2)), cooldown()),
            NO_ANCHORS,
            {},
        )
        assert (z.resolution, z.computed_class, z.check) == ("clean", "threshold", "compatible")

    def test_a_distance_rep_without_its_anchor_leaves_the_session_unresolved(self):
        s = session("run", "threshold", warmup(), rep(5, seg(m=1000, zone="Z4"), rest(min_=1)), cooldown())
        a = analyse_session(s, NO_ANCHORS, {})
        assert a.resolution == "unresolved" and a.untimed_work_bouts == 5
        assert a.check == "not_checked"
        assert "cannot be timed without the threshold anchor" in a.reason
        # No class read from the warm-up, cool-down and rests alone (the phase 3 review, P3-04).
        assert (a.computed_class, a.class_source, a.short_work) == (None, None, None)
        # With the anchor, the same session reads.
        assert analyse_session(s, PROFILE, {}).resolution == "clean"

    def test_a_bike_distance_rep_is_never_timed(self):
        s = session("bike", "threshold", warmup(), rep(3, seg(m=5000, pct=100), rest(min_=4)), cooldown())
        a = analyse_session(s, PROFILE, {})
        assert a.resolution == "unresolved" and a.reason.endswith("a bike distance has no speed anchor")

    def test_a_swim_without_css_is_unresolved(self):
        """Its 20-s rests are all it could time: they are not the structure, so no class
        (it read recovery from them before the phase 3 review's P3-04)."""
        s = session("swim", "threshold_css", rep(8, seg(m=200, pct=98), rest(sec=20)))
        a = analyse_session(s, NO_ANCHORS, {})
        assert a.resolution == "unresolved" and "CSS" in a.reason
        assert a.computed_class is None

    def test_no_structure_is_unresolved(self):
        a = analyse_session(session("run", "tempo"), PROFILE, {})
        assert (a.resolution, a.check, a.minutes) == ("unresolved", "not_checked", 0.0)

    def test_strength_is_not_analysed(self):
        from tests.traen.audit_yaml import strength_session, week_yaml
        from tests.traen.plan_rows import parse_week_text

        week = parse_week_text(
            week_yaml("2026-W28", [strength_session(day="mon", minutes=40, workout_type="lower", sid="s_str0000001")])
        )
        assert analyse_session(week.sessions[0], PROFILE, {}) is None

    def test_the_band_reader_bands_it_through_band_cuts(self, monkeypatch):
        """P2-11: the analysis bands through the executed band reader's own table, with
        no copy of the maps; an athlete's zone set moves the class with it."""
        calls = []
        real = bout_detector.band_cuts

        def spy(thresholds, zones=None):
            calls.append((thresholds.sport, thresholds.metric))
            return real(thresholds, zones)

        monkeypatch.setattr(bout_detector, "band_cuts", spy)
        s = session("bike", "tempo", warmup(), rep(3, seg(min_=15, pct=88), rest(min_=5)), cooldown())
        assert analyse_session(s, PROFILE, {}).computed_class == "tempo"
        assert calls == [("bike", "power")]
        # An athlete whose Z4 starts at 0.87 of FTP reads the same reps as threshold.
        moved = [
            {"name": "Z1", "lower": 0.0, "upper": 0.55},
            {"name": "Z2", "lower": 0.55, "upper": 0.75},
            {"name": "Z3", "lower": 0.75, "upper": 0.87},
            {"name": "Z4", "lower": 0.87, "upper": 1.05},
            {"name": "Z5", "lower": 1.05, "upper": 1.20},
            {"name": "Z6", "lower": 1.20, "upper": None},
        ]
        a = analyse_session(s, PROFILE, {("bike", "power"): moved})
        assert a.computed_class == "threshold" and a.label_minutes["threshold"] == pytest.approx(45.0)

    def test_an_individual_lt1_moves_the_easy_boundary(self):
        """A 35-min run at 0.80 of threshold speed: above the 0.78 proxy it is endurance;
        under an individual LT1 at 0.82 it is below the lower boundary, so recovery-shaped."""
        s = session("run", "easy", seg(min_=35, pct=80))
        assert analyse_session(s, {"threshold_speed": 4.0}, {}).computed_class == "endurance"
        assert analyse_session(s, {"threshold_speed": 4.0, "lt1_speed": 3.28}, {}).computed_class == "recovery"

    def test_a_session_mixing_anchors_renders_on_the_one_carrying_its_work(self):
        """An HR-capped warm-up before pace reps: the reps are read on pace, and the HR
        warm-up keeps its own zone's label."""
        s = session(
            "run",
            "threshold",
            seg(min_=15, zone="Z2", of="lthr_run", intent="warmup"),
            rep(4, seg(min_=8, pct=97), rest(min_=2)),
            seg(min_=10, zone="Z1", of="lthr_run", intent="cooldown"),
        )
        a = analyse_session(s, PROFILE, {})
        assert (a.computed_class, a.check) == ("threshold", "compatible")
        assert a.label_minutes == {"endurance": pytest.approx(33.0), "threshold": pytest.approx(32.0)}
        assert a.mixed_anchors is True
        hr_only = analyse_session(session("run", "easy", seg(min_=45, zone="Z2", of="lthr_run")), PROFILE, {})
        assert hr_only.computed_class == "endurance" and hr_only.check == "compatible"
        assert hr_only.mixed_anchors is False

    def test_an_open_warm_up_before_pace_reps_is_not_mixed_anchors(self):
        """A fallback bout names no anchor, so it cannot mix one."""
        s = session("run", "threshold", warmup(15), rep(4, seg(min_=8, pct=97), rest(min_=2)), cooldown(10))
        assert analyse_session(s, PROFILE, {}).mixed_anchors is False


class TestTheMismatchFlag:
    def test_it_fires_on_a_clean_mismatch_with_the_arithmetic(self):
        a = analyse_session(_tempo_thursday(), PROFILE, {})
        assert (a.check, a.computed_class) == ("mismatch", "vo2max")
        assert a.reason == "18 of its 18 work minutes sit at 1.07 of threshold (vo2max)"

    def test_it_never_fires_above_the_fallback_budget(self):
        """Work at RPE 9 is 24 of 49 minutes: approximate, so not checked, whatever it reads."""
        s = session("run", "tempo", warmup(15), rep(6, seg(min_=4, rpe=10), rest(min_=2)), cooldown(10))
        a = analyse_session(s, PROFILE, {})
        assert a.resolution == "approximate" and a.approximate_share > 0.15
        assert a.check == "not_checked" and "RPE or open fallback" in a.reason

    def test_a_fallback_share_inside_the_budget_is_still_checked(self):
        """An open 10-min warm-up (loose by nature, clean) and a 5-min RPE cool-down
        inside a 45-min session: 11 % fallback, clean, and the vo2max reps flag."""
        s = session(
            "run",
            "tempo",
            warmup(10),
            rep(6, seg(min_=3, pct=107), rest(min_=2)),
            seg(min_=5, rpe=3, intent="cooldown", name="cd"),
        )
        a = analyse_session(s, PROFILE, {})
        assert a.approximate_share == pytest.approx(5 / 45, abs=0.005)
        assert (a.resolution, a.check) == ("clean", "mismatch")

    def test_a_type_the_class_cannot_check_is_never_flagged(self):
        s = session("run", "hills", warmup(), rep(8, seg(min_=1, pct=110), rest(min_=2)), cooldown())
        a = analyse_session(s, PROFILE, {})
        assert a.check == "not_checkable" and a.reason == "terrain sets the load, not pace"

    def test_a_class_the_work_is_too_little_to_read_says_so(self):
        """The volume gate reads recovery; the reps sit at 1.10. The arithmetic says the work
        is too little to read a band, not that 1.10 is recovery (the phase 3 review, P3-05)."""
        s = session("run", "threshold", warmup(15, pct=70), rep(4, seg(sec=30, pct=110), rest(min_=2)),
                    cooldown(10, pct=70))
        a = analyse_session(s, PROFILE, {})
        assert (a.computed_class, a.class_source, a.check) == ("recovery", "volume_gate", "mismatch")
        assert a.reason == "its 2 min of work at 1.10 of threshold is too little to read a band, so it reads recovery"
        # Run at 0.80 around the same reps, the easy running is what there is to read.
        easy = session("run", "threshold", warmup(15, pct=80), rep(4, seg(sec=30, pct=110), rest(min_=2)),
                       cooldown(10, pct=80))
        assert analyse_session(easy, PROFILE, {}).computed_class == "endurance"

    def test_a_mixed_reading_names_both_bands(self):
        s = session(
            "run",
            "threshold",
            warmup(),
            seg(min_=25, pct=91),
            seg(min_=15, pct=97),
            cooldown(),
        )
        a = analyse_session(s, PROFILE, {})
        assert a.computed_class == "mixed" and a.check == "mismatch"
        assert a.reason == "its 40 work minutes split between 25 min tempo and 15 min threshold (mixed)"


class TestASessionWithNoWorkLap:
    """The band reader reads the whole stream when no lap is typed work, so the session
    still has a class; its label check reads the same bouts. Each of these raised
    ``ValueError: min() iterable argument is empty`` in the arithmetic before the phase 3
    review's P3-01, on the write path, the audit and the backfill alike."""

    @pytest.mark.parametrize(
        ("sport", "workout_type", "steps", "computed", "reason"),
        [
            (
                "run", "easy", [seg(min_=40, pct=90, intent="recovery")], "tempo",
                "40 of its 40 minutes sit at 0.90 of threshold (tempo)",
            ),
            (
                "bike", "threshold", [warmup(15, pct=60), seg(min_=40, pct=70, intent="warmup"), cooldown(10, pct=55)],
                "endurance", "65 of its 65 minutes sit at 0.55-0.70 of FTP (endurance)",
            ),
            (
                "swim", "threshold_css", [seg(min_=30, pct=80, intent="technique")], "recovery",
                "30 of its 30 minutes sit at 0.80 of CSS (recovery)",
            ),
            (
                # A swim's laps are always trusted: with none typed work, only the volume gate reads it,
                # on the bouts' pace-weighted reading (50 here), never on the flat load (25).
                "swim", "threshold_css", [seg(min_=30, pct=100, intent="technique")], "endurance",
                "no lap is typed work, so its 30 min at 1.00 of CSS reads endurance",
            ),
        ],
        ids=["run typed recovery", "bike main block typed warmup", "swim set typed technique",
             "swim at CSS typed technique"],
    )
    def test_its_mismatch_is_explained_not_raised(self, sport, workout_type, steps, computed, reason):
        a = analyse_session(session(sport, workout_type, *steps), NO_ANCHORS, {})
        assert (a.resolution, a.computed_class, a.check) == ("clean", computed, "mismatch")
        assert a.work == [] and a.reason == reason


class TestTheSeams:
    def test_threshold_and_vo2max_pass_as_either_at_1_00_to_1_08(self):
        """Both readings at the seam, by W4a's 8-minute vo2max effort rule
        (domain_classifier.VO2MAX_MAX_EFFORT_MINUTES) and the doc's convention (W1 item 2:
        10-min reps lean threshold, 3-8 min reps lean vo2max). Bike 4 x 10 min at 1.06 of
        FTP reads threshold: compatible as labelled, and labelled vo2max it passes at the
        seam. Bike 4 x 6 min at 1.06 reads vo2max; labelled threshold, it passes at the seam."""
        long_reps = (warmup(), rep(4, seg(min_=10, pct=106), rest(min_=4)), cooldown())
        a = analyse_session(session("bike", "threshold", *long_reps), PROFILE, {})
        assert (a.computed_class, a.check, a.reason) == ("threshold", "compatible", None)
        a = analyse_session(session("bike", "vo2max", *long_reps), PROFILE, {})
        assert (a.computed_class, a.check) == ("threshold", "compatible")
        assert a.reason == "threshold/vo2max seam: work at 1.06 passes as either; 10-min reps lean threshold"
        short_reps = (warmup(), rep(4, seg(min_=6, pct=106), rest(min_=4)), cooldown())
        a = analyse_session(session("bike", "threshold", *short_reps), PROFILE, {})
        assert (a.computed_class, a.check) == ("vo2max", "compatible")
        assert a.reason == "threshold/vo2max seam: work at 1.06 passes as either; 6-min reps lean vo2max"
        v = analyse_session(
            session("run", "vo2max", warmup(), rep(4, seg(min_=4, zone="Z5a"), rest(min_=3)), cooldown()), PROFILE, {}
        )
        assert v.computed_class == "threshold" and v.check == "compatible" and "4-min reps lean vo2max" in v.reason

    def test_work_beyond_the_seam_still_flags(self):
        s = session("bike", "threshold", warmup(), rep(5, seg(min_=4, pct=115), rest(min_=4)), cooldown())
        assert analyse_session(s, PROFILE, {}).check == "mismatch"

    def test_recovery_never_contradicts_an_endurance_label_on_duration_alone(self):
        """A 40-min aerobic swim in the Recovery zone reads recovery by the volume gate."""
        s = session("swim", "aerobic_endurance", rep(10, seg(m=200, pct=82), rest(sec=20)))
        a = analyse_session(s, PROFILE, {})
        assert a.computed_class == "recovery" and a.check == "compatible"

    def test_the_easy_band_is_symmetric_an_endurance_reading_never_contradicts_a_recovery_label(self):
        """Reading 3 both ways: a recovery label over an endurance reading is compatible in
        every sport, and swim's aerobic_endurance row (endurance and tempo) accepts recovery."""
        for sport, steps in {
            "run": [seg(min_=75, pct=82)],
            "bike": [seg(min_=150, pct=65)],
            "swim": [rep(20, seg(m=200, pct=87), rest(sec=20))],  # Endurance is 0.85-0.90 (D256)
        }.items():
            a = analyse_session(session(sport, "recovery", *steps), PROFILE, {})
            assert (a.computed_class, a.check) == ("endurance", "compatible"), sport
        s = session("swim", "aerobic_endurance", rep(10, seg(m=200, pct=82), rest(sec=20)))
        assert analyse_session(s, PROFILE, {}).check == "compatible"

    def test_an_aerobic_swim_at_0_92_of_css_reads_tempo_quality_not_hard_and_no_mismatch(self):
        """D256 (E-S249, E-S250): 0.90-0.95 of CSS is the Tempo zone, heavy-domain work above the
        first threshold (about 0.89 of CS) and below MLSS. An aerobic set swum there (8 x 200 at 92 %)
        is tempo, compatible with its label, never hard by structure, and quality, not easy."""
        s = session("swim", "aerobic_endurance", rep(8, seg(m=200, pct=92), rest(sec=20)))
        a = analyse_session(s, PROFILE, {})
        assert (a.computed_class, a.check) == ("tempo", "compatible")
        assert (a.structure_hard, a.effective_intensity) == (False, "quality")

    def test_an_aerobic_swim_at_0_87_of_css_reads_endurance_and_easy(self):
        """Below Tempo (Endurance, 0.85-0.90 of CSS) an aerobic set stays easy."""
        s = session("swim", "aerobic_endurance", rep(10, seg(m=200, pct=87), rest(sec=20)))
        a = analyse_session(s, PROFILE, {})
        assert (a.computed_class, a.check) == ("endurance", "compatible")
        assert (a.structure_hard, a.effective_intensity) == (False, "easy")

    def test_a_threshold_swim_at_0_97_of_css_is_threshold_and_hard(self):
        """At CSS (0.95-1.02 since D256) intermittent work is threshold: 16 x 100 at 97 % is hard."""
        s = session("swim", "threshold_css", rep(16, seg(m=100, pct=97), rest(sec=15)))
        a = analyse_session(s, PROFILE, {})
        assert (a.computed_class, a.check) == ("threshold", "compatible")
        assert (a.structure_hard, a.structure_hard_reason, a.effective_intensity) == (True, "class threshold", "hard")

    def test_the_symmetry_is_the_checks_rule_not_the_tables_rows(self, monkeypatch):
        """Were a recovery row to list recovery alone, an endurance reading would still pass,
        and an endurance-only row would still take a recovery reading."""
        from traen.analytics.prescription import analysis
        from traen.schemas.plan_vocabulary import WorkoutTypeIntent, workout_type_intent

        def narrow(sport, workout_type):
            row = workout_type_intent(sport, workout_type)
            if workout_type == "recovery":
                return WorkoutTypeIntent(compatible=frozenset({"recovery"}))
            return row

        monkeypatch.setattr(analysis, "workout_type_intent", narrow)
        a = analyse_session(session("bike", "recovery", seg(min_=150, pct=65)), PROFILE, {})
        assert (a.computed_class, a.check) == ("endurance", "compatible")
        t = analyse_session(session("bike", "threshold", seg(min_=150, pct=65)), PROFILE, {})
        assert t.check == "mismatch"  # the easy band only softens easy rows

    def test_a_sweet_spot_never_flags_tempo_against_threshold(self):
        for pct in (86, 92):
            s = session("bike", "sweet_spot", warmup(), rep(3, seg(min_=15, pct=pct), rest(min_=5)), cooldown())
            assert analyse_session(s, PROFILE, {}).check == "compatible"


class TestTheEffectiveIntensity:
    def test_a_structure_hard_session_under_a_quality_label_reads_hard_by_structure(self):
        """A run tempo is quality by its label since D255(a); its VO2max reps make it hard."""
        a = analyse_session(_tempo_thursday(), PROFILE, {})
        assert (a.label_intensity, a.effective_intensity, a.effective_by) == ("quality", "hard", "structure")
        assert a.structure_hard_reason == "class vo2max"

    def test_twenty_minutes_in_the_threshold_band_make_it_hard(self):
        """A long run with 24 min at threshold in it still reads endurance, but is hard."""
        s = session("run", "long", seg(min_=70, pct=82), seg(min_=24, pct=97), seg(min_=10, pct=80))
        a = analyse_session(s, PROFILE, {})
        assert a.computed_class == "endurance" and a.check == "compatible"
        assert (a.effective_intensity, a.effective_by) == ("hard", "structure")
        assert a.structure_hard_reason == "24 min in the threshold band"

    def test_ten_minutes_in_the_high_domain_make_it_hard(self):
        s = session(
            "run", "long", seg(min_=80, pct=82), rep(5, seg(min_=2, pct=106), rest(min_=2)), seg(min_=10, pct=80)
        )
        a = analyse_session(s, PROFILE, {})
        assert a.effective_intensity == "hard" and a.structure_hard_reason == "10 min in the high domain"

    def test_the_sweet_spot_rule_of_227_holds(self):
        """3 x 15 min at 0.92: 45 threshold-band minutes, and still quality, not hard."""
        s = session("bike", "sweet_spot", warmup(), rep(3, seg(min_=15, pct=92), rest(min_=5)), cooldown())
        a = analyse_session(s, PROFILE, {})
        assert a.computed_class == "threshold" and a.structure_hard is True
        assert (a.effective_intensity, a.effective_by) == ("quality", "label")
        vo2 = analyse_session(
            session("bike", "sweet_spot", warmup(), rep(5, seg(min_=4, pct=115), rest(min_=4)), cooldown()), PROFILE, {}
        )
        assert (vo2.effective_intensity, vo2.effective_by) == ("hard", "structure")

    def test_both_agree(self):
        a = analyse_session(
            session("run", "threshold", warmup(), rep(3, seg(min_=10, pct=97), rest(min_=2)), cooldown()), PROFILE, {}
        )
        assert (a.effective_intensity, a.effective_by) == ("hard", "both")
        e = analyse_session(session("run", "easy", seg(min_=45, pct=82)), PROFILE, {})
        assert (e.effective_intensity, e.effective_by) == ("easy", "both")

    def test_a_hard_label_is_never_softened_by_the_structure(self):
        a = analyse_session(session("run", "threshold", seg(min_=45, pct=82)), PROFILE, {})
        assert a.check == "mismatch"
        assert (a.effective_intensity, a.effective_by) == ("hard", "label")

    def test_an_unresolved_structure_leaves_the_label_standing(self):
        s = session("run", "easy", warmup(), rep(5, seg(m=1000, pct=107), rest(min_=1)), cooldown())
        a = analyse_session(s, NO_ANCHORS, {})
        assert a.resolution == "unresolved"
        assert (a.effective_intensity, a.effective_by, a.structure_hard) == ("easy", "label", False)


#: Planned swim shapes with the class main computed before the flat load (read on 11d8b3143, with
#: this very builder): workout type, steps, stored minutes, profile, class. On the last two the
#: untimed warm-up's share of the stored minutes is in the gate's reading, as it was there.
CLASS_BEFORE_THE_FLAT_LOAD = {
    "technique half hour at CSS": (
        "threshold_css", [seg(min_=30, pct=100, intent="technique")], 30, {}, "endurance",
    ),
    "technique half hour at 80": (
        "threshold_css", [seg(min_=30, pct=80, intent="technique")], 30, {}, "recovery",
    ),
    "technique 45 at 82": ("aerobic_endurance", [seg(min_=45, pct=82, intent="technique")], 45, {}, "endurance"),
    "technique 45 at 80": ("aerobic_endurance", [seg(min_=45, pct=80, intent="technique")], 45, {}, "recovery"),
    "easy 58 at 70": ("recovery", [seg(min_=58, pct=70)], 58, {}, "recovery"),
    "work 55 at 80": ("aerobic_endurance", [seg(min_=55, pct=80)], 55, {}, "endurance"),
    "work 75 at 70": ("aerobic_endurance", [seg(min_=75, pct=70)], 75, {}, "endurance"),
    "drill 30 rpe 8": ("drill", [seg(min_=30, rpe=8, intent="technique")], 30, {}, "endurance"),
    "open 50": ("recovery", [seg(min_=50, intent="technique")], 50, {}, "recovery"),
    "technique 30 at CSS stored 60": ("drill", [seg(min_=30, pct=100, intent="technique")], 60, {}, "endurance"),
    "technique 30 at 80 stored 90": ("drill", [seg(min_=30, pct=80, intent="technique")], 90, {}, "recovery"),
    "threshold 10x100": (
        "threshold_css",
        [warmup(10, pct=70), rep(10, seg(m=100, pct=100), rest(sec=20)), cooldown(5, pct=60)],
        40, {"css": 1.0}, "threshold",
    ),
    "offset 2000": ("aerobic_endurance", [seg(m=2000, offset="+5s/100m")], 35, {"css": 1.0}, "threshold"),
    "few sprints after a fast warm-up": (
        "sprint_speed", [warmup(45, pct=90), rep(4, seg(sec=15, pct=130), rest(sec=40))], 48.7, {}, "endurance",
    ),
    "untimed warm-up, timed drill": (
        "drill", [seg(m=1500, pct=100, intent="warmup"), seg(min_=20, pct=90, intent="technique")],
        55, {}, "endurance",
    ),
    "untimed easy warm-up, timed drill": (
        "drill", [seg(m=600, pct=70, intent="warmup"), seg(min_=20, pct=90, intent="technique")],
        35, {}, "recovery",
    ),
}


class TestASwimsClassDoesNotMoveWithItsLoad:
    """A flat load says nothing about intensity (E-S107), so a planned swim's volume gate reads its
    bouts' pace-weighted reading instead (hours x CSS fraction cubed x 100): never a load, never
    shown as one, and the class is what it was before the load went flat."""

    @pytest.mark.parametrize("shape", sorted(CLASS_BEFORE_THE_FLAT_LOAD))
    def test_the_class_is_what_it_was_before_the_flat_load(self, shape):
        kind, steps, minutes, profile, computed = CLASS_BEFORE_THE_FLAT_LOAD[shape]
        assert analyse_session(session("swim", kind, *steps, minutes=minutes), profile, {}).computed_class == computed

    @pytest.mark.parametrize("tss", [None, 10.0, 39.0, 48.0, 120.0])
    def test_an_easy_swim_under_an_hour_stays_recovery_whatever_its_load(self, tss):
        easy = session("swim", "recovery", seg(min_=58, pct=70), minutes=58)
        a = analyse_session(easy, PROFILE, {}, tss=tss)
        assert a.computed_class == "recovery"
        if tss is None:
            assert a.tss > 40.0  # the forecast's own load is past the gate, and is still reported

    @pytest.mark.parametrize("tss", [None, 10.0, 39.0, 48.0, 120.0])
    def test_a_swim_at_css_stays_endurance_whatever_its_load(self, tss):
        at_css = session("swim", "threshold_css", seg(min_=30, pct=100, intent="technique"), minutes=30)
        a = analyse_session(at_css, PROFILE, {}, tss=tss)
        assert a.computed_class == "endurance"
        if tss is None:
            assert a.tss == swim_load(1800.0)  # the reading is never shown as the load

    def test_a_runs_gate_still_reads_the_load(self):
        easy = session("run", "recovery", seg(min_=58, pct=70), minutes=58)
        assert analyse_session(easy, PROFILE, {}, tss=39.0).computed_class == "recovery"
        assert analyse_session(easy, PROFILE, {}, tss=48.0).computed_class == "endurance"
