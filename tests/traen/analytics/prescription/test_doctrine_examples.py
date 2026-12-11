"""Every doctrine example session classifies compatibly (session stimulus W1a).

Each row is an archetype or a quick-reference dose from a session skill (deleted with the
in-app agents: ``b5ff3d60:.claude/skills/``), written
as a structured session with the intensity the skill names, and labelled with the
``workout_type`` that skill's session type is authored under. The prescription analysis
must compute a class the compatibility table accepts for that type, on a clean
resolution. A row cites its source: CS = ``cycling-sessions`` (SKILL.md's quick-reference
table and ``references/session-*.md`` archetypes), RS = ``running-sessions``
(``references/session_types/<type>/<type>.md`` archetypes; zones Z1-Z5c of threshold
speed), SW = ``swimming-sessions`` (SKILL.md's session types; zones of CSS).
"""

from __future__ import annotations

import pytest

from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session, warmup
from traen.analytics.prescription import analyse_session

#: Anchors the distance examples need (threshold 4.0 m/s, CSS 1.0 m/s, FTP 250 W).
PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "css": 1.0}

EXAMPLES = [
    # ── bike (CS) ──
    ("CS recovery: 30-60 min Z1", "bike", "recovery", [seg(min_=45, pct=50)]),
    ("CS endurance Z2: 60-240 min", "bike", "endurance", [seg(min_=150, pct=65)]),
    ("CS tempo: 3 x 20 min Z3", "bike", "tempo", [warmup(), rep(3, seg(min_=20, pct=83), rest(min_=5)), cooldown()]),
    ("CS tempo: continuous 40-60 min", "bike", "tempo", [warmup(), seg(min_=50, pct=80), cooldown()]),
    (
        "CS sweet spot: 3 x 15 min at 88-94 %",
        "bike",
        "sweet_spot",
        [warmup(), rep(3, seg(min_=15, pct=91), rest(min_=5)), cooldown()],
    ),
    (
        "CS sweet spot: 2 x 20 min at 88 %",
        "bike",
        "sweet_spot",
        [warmup(), rep(2, seg(min_=20, pct=88), rest(min_=5)), cooldown()],
    ),
    (
        "CS threshold, classic steady: 3 x 15 min",
        "bike",
        "threshold",
        [warmup(), rep(3, seg(min_=15, pct=100), rest(min_=4)), cooldown()],
    ),
    (
        "CS threshold, cruise: 6 x 8 min",
        "bike",
        "threshold",
        [warmup(), rep(6, seg(min_=8, pct=102), rest(min_=2)), cooldown()],
    ),
    ("CS threshold, continuous: 1 x 30-40 min", "bike", "threshold", [warmup(), seg(min_=35, pct=97), cooldown()]),
    (
        "CS over-unders: 3 x (alternating 2 min 95-99 % / 1 min 105-115 %)",
        "bike",
        "over_under",
        [warmup(), rep(3, rep(3, seg(min_=2, pct=97), seg(min_=1, pct=110)), rest(min_=5)), cooldown()],
    ),
    ("CS VO2max: 5 x 4 min Z5", "bike", "vo2max", [warmup(), rep(5, seg(min_=4, pct=115), rest(min_=4)), cooldown()]),
    (
        "CS VO2max micro-intervals: 3 x 10 x 30/30",
        "bike",
        "vo2max",
        [warmup(), rep(3, rep(10, seg(sec=30, pct=120), rest(sec=30)), rest(min_=5)), cooldown()],
    ),
    (
        "CS anaerobic, classic 30 s SIT: 4-6 x 30 s / 4 min",
        "bike",
        "anaerobic",
        [warmup(), rep(5, seg(sec=30, pct=170), rest(min_=4)), cooldown()],
    ),
    (
        "CS anaerobic, SEPT: 2 x (4 x 20-40 s / 3-5 min)",
        "bike",
        "anaerobic",
        [warmup(), rep(2, rep(4, seg(sec=30, pct=150), rest(min_=4)), rest(min_=8)), cooldown()],
    ),
    (
        "CS anaerobic, 1-min bridge: 2 x 5 x 1 min",
        "bike",
        "anaerobic",
        [warmup(), rep(2, rep(5, seg(min_=1, pct=135), rest(sec=45)), rest(min_=7)), cooldown()],
    ),
    (
        "CS sprint, seated short-sprint block: 3 x 4 x 6 s",
        "bike",
        "sprint",
        [warmup(), rep(3, rep(4, seg(sec=6, pct=200), rest(min_=2)), rest(min_=5)), cooldown()],
    ),
    (
        "CS sprint, rolling peak-speed: 6-8 x 8-12 s / 3-5 min",
        "bike",
        "sprint",
        [warmup(), rep(7, seg(sec=10, pct=180), rest(min_=4)), cooldown()],
    ),
    (
        "CS sprint, embedded micro-dose in an endurance ride",
        "bike",
        "endurance",
        [seg(min_=40, pct=65), rep(6, seg(sec=7, pct=180), seg(min_=5, pct=60)), seg(min_=20, pct=65)],
    ),
    # ── run (RS) ──
    ("RS recovery, flat next-day reset: 25-45 min", "run", "recovery", [seg(min_=35, zone="Z1")]),
    (
        "RS recovery, run-walk: 8 x (4 min run / 1 min walk)",
        "run",
        "recovery",
        [rep(8, seg(min_=4, zone="Z1"), rest(min_=1))],
    ),
    ("RS endurance, standard continuous: 45-75 min", "run", "easy", [seg(min_=60, zone="Z2")]),
    ("RS endurance, medium-long: 75-120 min", "run", "long", [seg(min_=100, zone="Z2")]),
    (
        "RS steady, long run with a steady insert",
        "run",
        "long",
        [seg(min_=80, zone="Z2"), seg(min_=30, zone="Z3"), seg(min_=10, zone="Z2")],
    ),
    ("RS steady, continuous 30-50 min", "run", "tempo", [warmup(), seg(min_=40, zone="Z3"), cooldown()]),
    (
        "RS tempo, cruise tempo: 3 x 10 min",
        "run",
        "tempo",
        [warmup(), rep(3, seg(min_=10, pct=91), rest(min_=2)), cooldown()],
    ),
    ("RS tempo, continuous classic: 20-40 min", "run", "tempo", [warmup(), seg(min_=30, pct=92), cooldown()]),
    (
        "RS threshold, cruise intervals: 5 x 6 min",
        "run",
        "threshold",
        [warmup(), rep(5, seg(min_=6, zone="Z4"), rest(sec=75)), cooldown()],
    ),
    (
        "RS threshold, long reps: 3 x 12 min",
        "run",
        "threshold",
        [warmup(), rep(3, seg(min_=12, pct=97), rest(min_=2)), cooldown()],
    ),
    (
        "RS threshold, float: 8 x 1 km at threshold",
        "run",
        "threshold",
        [warmup(), rep(8, seg(m=1000, pct=100), rest(min_=1)), cooldown()],
    ),
    ("RS threshold, continuous cruise: 20-40 min", "run", "threshold", [warmup(), seg(min_=25, zone="Z4"), cooldown()]),
    (
        "RS over-unders, broken long-wave: 3 x 9 min",
        "run",
        "threshold",
        [warmup(), rep(3, rep(3, seg(min_=2, pct=97), seg(min_=1, pct=106)), rest(min_=3)), cooldown()],
    ),
    (
        "RS VO2max, classic long-interval: 5 x 4 min",
        "run",
        "vo2max",
        [warmup(), rep(5, seg(min_=4, zone="Z5b"), rest(min_=3)), cooldown()],
    ),
    (
        "RS VO2max, two-minute density: 8 x 2 min",
        "run",
        "vo2max",
        [warmup(), rep(8, seg(min_=2, pct=108), rest(sec=90)), cooldown()],
    ),
    (
        "RS VO2max, short-float micro-intervals: 2 x 10 x 30/30",
        "run",
        "vo2max",
        [warmup(), rep(2, rep(10, seg(sec=30, zone="Z5b"), rest(sec=30)), rest(min_=4)), cooldown()],
    ),
    (
        "RS anaerobic capacity, classic 200 m repeats: 7 x 200 m",
        "run",
        "speed",
        [warmup(), rep(7, seg(m=200, pct=125), rest(min_=3)), cooldown()],
    ),
    (
        "RS anaerobic capacity, time-based microdose: 8 x 25 s",
        "run",
        "speed",
        [warmup(), rep(8, seg(sec=25, pct=125), rest(min_=2.5)), cooldown()],
    ),
    (
        "RS speed endurance, short-rep production: 8 x 25 s",
        "run",
        "speed",
        [warmup(), rep(8, seg(sec=25, pct=120), rest(min_=3)), cooldown()],
    ),
    (
        "RS sprint, endurance-runner alactic microdose: 6 x 10 s",
        "run",
        "speed",
        [warmup(), rep(6, seg(sec=10, pct=140), rest(min_=3)), cooldown()],
    ),
    # ── swim (SW) ──
    (
        "SW recovery: 25-100 m repeats, roomy send-offs",
        "swim",
        "recovery",
        [rep(12, seg(m=100, zone="Recovery"), rest(sec=30))],
    ),
    (
        "SW aerobic endurance: 10 x 200 m below CSS",
        "swim",
        "aerobic_endurance",
        [
            seg(m=300, pct=80, intent="warmup"),
            # "Just below CSS": the Tempo zone since D256 (0.90-0.95, E-S249), which the label accepts.
            rep(10, seg(m=200, pct=90), rest(sec=20)),
            seg(m=200, pct=80, intent="cooldown"),
        ],
    ),
    (
        "SW threshold/CSS: 8 x 200 m",
        "swim",
        "threshold_css",
        [
            seg(m=300, pct=80, intent="warmup"),
            rep(8, seg(m=200, pct=98), rest(sec=20)),
            seg(m=200, pct=80, intent="cooldown"),
        ],
    ),
    (
        "SW threshold/CSS: 16 x 100 m at CSS",
        "swim",
        "threshold_css",
        [
            seg(m=300, pct=80, intent="warmup"),
            rep(16, seg(m=100, zone="Threshold"), rest(sec=15)),
            seg(m=200, pct=80, intent="cooldown"),
        ],
    ),
    (
        "SW VO2/aerobic power: 12 x 100 m, 15-25 s rest",
        "swim",
        "vo2_aerobic_power",
        [
            seg(m=400, pct=80, intent="warmup"),
            rep(12, seg(m=100, pct=105), rest(sec=20)),
            seg(m=200, pct=80, intent="cooldown"),
        ],
    ),
    (
        "SW sprint speed: 8 x 25 m, 45-120 s rest",
        "swim",
        "sprint_speed",
        [
            seg(m=400, pct=80, intent="warmup"),
            rep(8, seg(m=25, pct=115), rest(sec=90)),
            seg(m=200, pct=80, intent="cooldown"),
        ],
    ),
    (
        "SW sprint speed: 12 x 15 m",
        "swim",
        "sprint_speed",
        [
            seg(m=400, pct=80, intent="warmup"),
            rep(12, seg(m=15, pct=120), rest(sec=60)),
            seg(m=200, pct=80, intent="cooldown"),
        ],
    ),
]


@pytest.mark.parametrize(("name", "sport", "workout_type", "steps"), EXAMPLES, ids=[e[0] for e in EXAMPLES])
def test_every_doctrine_example_classifies_compatibly(name, sport, workout_type, steps):
    analysis = analyse_session(session(sport, workout_type, *steps), PROFILE, {})
    assert analysis is not None
    assert analysis.resolution == "clean", (name, analysis.reason)
    assert analysis.check == "compatible", (name, analysis.computed_class, analysis.reason)


def test_the_examples_cover_every_checkable_type():
    """Every checkable workout type of every sport has at least one doctrine example."""
    from traen.schemas.plan_vocabulary import WORKOUT_TYPE_TABLE

    covered = {(sport, wt) for _, sport, wt, _ in EXAMPLES}
    checkable = {
        (sport, wt) for sport, rows in WORKOUT_TYPE_TABLE.items() for wt, row in rows.items() if row.compatible
    }
    assert checkable - covered == set()
