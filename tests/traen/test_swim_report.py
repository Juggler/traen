"""The swim-report contract, gate, and artifact builders — no model involved.

The anchor case is the worked example: a made-up session in the shape and notation
of the design doc's (CSS 1:20, 60 minutes, a send-off, a Danish "pr", a pull buoy
spelt by ear). It is the DEVELOPMENT example, so
it pins the arithmetic; the failure modes below are what actually protect the
feature, and they are deliberately not variations on it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from traen.analytics.swim_report_gate import (
    apply_choice,
    canonical_to_set,
    describe_canonical,
    run_gate,
    set_to_agreement_form,
    set_to_canonical,
    to_canonical,
)
from traen.schemas.swim_report import ParseFlag, SwimReport, SwimSet
from traen.swim_load import swim_load
from traen.transformers.swim_report import (
    EFFORT_RANK,
    build_interval_analysis,
    build_splits,
    pace_weighted_measure,
    resolve_report,
    resolve_set,
)

CSS_1_20 = 80.0  # seconds per 100 m


def _stated(*fields: str) -> list[str]:
    """The fields on a set whose value the athlete actually stated."""
    return list(fields)


def worked_example() -> SwimReport:
    """The made-up session, as it should parse."""
    return SwimReport(
        text=(
            "Total time 60 min\n600m WU\n3x4x25 easy/moderate/hard with finger paddles\n"
            "50 easy\n7x100m st. 2:00. Avg pace 1:23\n100 easy\n"
            "3x300 easy with pul boi. 5:09 pr 300m. 30 sec pause\n150 swim down"
        ),
        pool_length_m=25,
        total_minutes=60,
        css_seconds_per_100m=CSS_1_20,
        sets=[
            SwimSet(
                order=1, label="600m WU", intent="warmup",
                rep_distance_m=600, rep_seconds=720,
                intensity=["easy"], intensity_scope="set",
                stated=_stated("rep_distance_m"),
            ),
            SwimSet(
                order=2, label="3x4x25 easy/moderate/hard with finger paddles", intent="work",
                rounds=4, reps=3, rep_distance_m=25,
                rep_seconds_each=[23, 21, 19], send_off_seconds=30,
                equipment=["paddles"],
                intensity=["easy", "moderate", "hard"], intensity_scope="rep",
                # The athlete stated the distances, kit and efforts; the 0:23/
                # 0:21/0:19 splits are the parse's coaching estimate.
                stated=_stated("rep_distance_m", "equipment", "intensity"),
            ),
            SwimSet(
                order=3, label="50 easy", intent="recovery",
                rep_distance_m=50, rep_seconds=60,
                intensity=["easy"], intensity_scope="set",
                stated=_stated("rep_distance_m", "intensity"),
            ),
            SwimSet(
                order=4, label="7x100m st. 2:00. Avg pace 1:23", intent="work",
                reps=7, rep_distance_m=100, rep_seconds=83, send_off_seconds=120,
                stated=_stated("rep_distance_m", "rep_seconds", "send_off_seconds"),
            ),
            SwimSet(
                order=5, label="100 easy", intent="recovery",
                rep_distance_m=100, rep_seconds=120,
                intensity=["easy"], intensity_scope="set",
                stated=_stated("rep_distance_m", "intensity"),
            ),
            SwimSet(
                order=6, label="3x300 easy with pul boi. 5:09 pr 300m. 30 sec pause", intent="work",
                reps=3, rep_distance_m=300, rep_seconds=309, send_off_seconds=339,
                equipment=["pull_buoy"],
                intensity=["easy"], intensity_scope="set",
                stated=_stated("rep_distance_m", "rep_seconds", "rest_seconds", "equipment"),
            ),
            SwimSet(
                order=7, label="150 swim down", intent="cooldown",
                rep_distance_m=150, rep_seconds=180,
                stated=_stated("rep_distance_m"),
            ),
        ],
    )


# ── the worked example ───────────────────────────────────────────────────────


def test_worked_example_distance():
    assert worked_example().distance_m == 2800


def test_worked_example_timing_and_dead_time():
    result = run_gate(worked_example())
    # 53:39 of swimming inside a 60:00 envelope; the residual is deck time and is
    # reported as itself rather than smeared back into the sets.
    assert result.swum_seconds == pytest.approx(3219, abs=2)
    assert result.dead_time_seconds == pytest.approx(381, abs=2)


def test_the_confirm_shows_the_flat_load_on_the_stated_total():
    report = worked_example()
    assert report.total_minutes
    assert run_gate(report).estimated_tss == swim_load(report.total_minutes * 60.0)


def test_the_confirm_shows_no_load_without_a_stated_total_and_asks_nothing_new():
    """The total the confirm will store is the plan's then, which the gate does not hold. An
    unstated total stays an info, as it was."""
    result = run_gate(worked_example().model_copy(update={"total_minutes": None}))
    assert result.estimated_tss is None
    (flag,) = [f for f in result.flags if f.code == "TOTAL_UNSTATED"]
    assert flag.severity == "info"
    # The log's or the plan's minutes become the session's, so it is no longer only the swimming.
    assert "elapsed is the swimming" not in flag.message
    assert "already logged or planned" in flag.message


def test_the_confirm_shows_the_flat_load_without_a_css():
    report = worked_example().model_copy(update={"css_seconds_per_100m": None})
    assert run_gate(report).estimated_tss == swim_load(report.total_minutes * 60.0)


def test_worked_example_has_no_blocking_flags():
    result = run_gate(worked_example())
    assert result.blocking == []


def test_worked_example_marks_inferred_paces_only():
    """The four easy sets are coaching estimates; the two stated sets are not."""
    result = run_gate(worked_example())
    inferred = {f.set_order for f in result.flags if f.code == "PACE_NOT_STATED"}
    assert inferred == {1, 2, 3, 5, 7}


def test_stated_sets_carry_the_session():
    """The intensity-weighted premise, checked rather than asserted."""
    report = worked_example()
    resolved = resolve_report(report)
    by_order = {rs.order: rs for rs in resolved}
    total = pace_weighted_measure(report, resolved)
    stated = pace_weighted_measure(report, [by_order[4], by_order[6]])
    assert stated / total > 0.55


def test_easy_pace_error_barely_moves_the_answer():
    """A 14 % error on every easy set — 2:00/100 guessed as 1:45 — must stay a
    small share of session load, and land in dead time rather than in the sets.

    Under the cubed speed ratio (2026-09-03) it is about 6.7 % (2.8 of 41.8
    TSS); it was under 4 % squared. The exponent raises every pace's leverage
    on load, easy or hard — the premise that the STATED sets carry the session
    (`test_stated_sets_carry_the_session`) is what keeps the inferred easy ones
    a minority, and it holds more strongly cubed, not less."""
    report = worked_example()
    faster = report.model_copy(
        update={
            "sets": [
                s.model_copy(update={"rep_seconds": s.rep_seconds * 0.875})
                if s.order in (1, 3, 5, 7)
                else s
                for s in report.sets
            ]
        }
    )
    base, alt = run_gate(report), run_gate(faster)
    measured, moved = (pace_weighted_measure(r, resolve_report(r)) for r in (report, faster))
    assert measured == pytest.approx(41.8, abs=1.0)
    assert abs(moved - measured) / measured < 0.07
    assert alt.estimated_tss == base.estimated_tss  # the load shown reads the clock alone
    assert alt.dead_time_seconds > base.dead_time_seconds


# ── artifacts ────────────────────────────────────────────────────────────────


def test_splits_cover_every_rep_and_rest():
    resolved = resolve_report(worked_example())
    splits = build_splits(resolved)
    work = [s for s in splits if s.split_type in ("work", "warmup", "cooldown")]
    assert len(work) == 1 + 12 + 7 + 3 + 1
    # The two easy swims between the work sets are recovery laps, with their distance.
    assert [s.distance_meters for s in splits if s.split_type == "recovery" and s.distance_meters] == [50, 100]
    # Numbered from 0 and with the wall rests typed `recovery`, as a device's laps are (BH-81).
    assert [s.split_order for s in splits] == list(range(len(splits)))
    assert {s.split_type for s in splits if s.distance_meters is None} == {"recovery"}
    # The threshold set's laps carry the pace the athlete actually read off the clock, in
    # the column's unit: 1:23 per 100 m is 13:50 per km (BH-13).
    hundreds = [s for s in work if s.distance_meters == 100 and s.duration_seconds == 83]
    assert len(hundreds) == 7
    assert {s.avg_pace for s in hundreds} == {"13:50"}


def test_interval_analysis_matches_the_adherence_reader():
    """The shape `analytics/adherence.py::_extract_actual_bouts` consumes."""
    from traen.analytics.adherence import _extract_actual_bouts

    analysis = build_interval_analysis(resolve_report(worked_example()))
    bouts = _extract_actual_bouts(analysis)
    assert len(bouts) == 12 + 7 + 3
    hundreds = [b for b in bouts if b.distance_m == 100]
    assert len(hundreds) == 7
    assert hundreds[0].duration_sec == 83
    assert hundreds[0].recovery_sec_after == pytest.approx(37)


def test_summary_pace_counts_swimming_only():
    """Three different durations live in one session and only one is a pace
    numerator: elapsed carries the coach explaining the set, the in-water
    envelope carries rest at the wall, and neither is time the athlete swam.
    2x100 @1:40 off 20 s rest is a 1:40/100 session, not 1:50/100."""
    from traen.transformers.manual import ManualTransformer

    report = SwimReport(
        text="2x100 on 1:40, 20 sec rest",
        css_seconds_per_100m=CSS_1_20,
        sets=[
            SwimSet(
                order=1, label="2x100", intent="work",
                reps=2, rep_distance_m=100, rep_seconds=100, rest_seconds=20,
                stated=_stated("rep_distance_m", "rep_seconds", "rest_seconds"),
            )
        ],
    )
    result = ManualTransformer().transform(
        {
            "sport": "swim", "title": "Pool", "date": "2026-07-28",
            "duration_minutes": 30, "source": "chat", "rpe": 5,
            "swim_report": report.model_dump(mode="json"),
        },
    )
    assert result.avg_pace == "16:40"  # 1:40 per 100 m, stored per km like every other swim pace


_TIMED_HUNDREDS = SwimSet(
    order=2, label="4x100 @1:40", intent="work", reps=4, rep_distance_m=100, rep_seconds=100,
    stated=_stated("rep_distance_m", "rep_seconds"),
)


def _stored_pace(*sets: SwimSet, css: float | None = None, total_m: int | None = None) -> str | None:
    """The ``avg_pace`` a 20-minute self-report of these sets stores."""
    from traen.transformers.manual import ManualTransformer

    report = SwimReport(text="made-up swim", css_seconds_per_100m=css, total_distance_m=total_m, sets=list(sets))
    return ManualTransformer().transform({
        "sport": "swim", "title": "Pool", "date": "2026-07-28", "duration_minutes": 20, "source": "chat",
        "swim_report": report.model_dump(mode="json"),
    }).avg_pace


def test_a_report_the_athlete_timed_rep_by_rep_stores_their_pace():
    assert _stored_pace(_TIMED_HUNDREDS.model_copy(update={"order": 1})) == "16:40"  # 1:40 per 100 m


@pytest.mark.parametrize(
    "first, css",
    [
        # No CSS: the 400 has no time at all, yet its metres divided the 4x100's 400 s (0:50/100 m).
        (SwimSet(order=1, label="400 easy", intent="warmup", rep_distance_m=400, stated=_stated("rep_distance_m")),
         None),
        # With a CSS the parse's estimate times it: an estimate, not a measurement.
        (SwimSet(order=1, label="400 easy", intent="warmup", rep_distance_m=400, rep_seconds=480,
                 stated=_stated("rep_distance_m")), CSS_1_20),
        # A timed part with no distance holds metres nobody knows.
        (SwimSet(order=1, label="10 min easy", intent="warmup", rep_seconds=600, stated=_stated("rep_seconds")),
         CSS_1_20),
    ],
    ids=["untimed 400, no CSS", "estimated 400", "10 min, no distance"],
)
def test_a_report_with_an_untimed_part_stores_no_pace(first, css):
    """The 4x100's 1:40 is that set's pace, not the swim's: stored as its average it would be weighted by the
    whole distance (the query's ``weighted_pace``), so a report with any metre untimed has no pace."""
    assert _stored_pace(first, _TIMED_HUNDREDS, css=css) is None


def test_a_rep_time_over_a_distance_nobody_stated_is_no_pace():
    """``timed_swim`` reads the stated distance too, not only a stated time: a 4x100 whose 100 the fill gave."""
    filled = _TIMED_HUNDREDS.model_copy(
        update={"order": 1, "stated": _stated("rep_seconds"), "estimated": ["rep_distance_m"]}
    )
    assert _stored_pace(filled) is None


def test_a_stated_total_beyond_the_timed_reps_leaves_no_pace():
    """The athlete's 2 km is the swim; the timed 4x100 is 400 m of it."""
    only = _TIMED_HUNDREDS.model_copy(update={"order": 1})
    assert (_stored_pace(only, total_m=400), _stored_pace(only, total_m=2000)) == ("16:40", None)


def test_a_report_with_no_timed_rep_stores_no_pace():
    """A send-off is the clock the reps leave on, not a rep time: the 1:40 inside a stated 1:50 send-off is
    the parse's estimate, as is the warm-up's time, so nothing the athlete timed is left to divide."""
    estimated = SwimSet(order=1, label="400 easy", intent="warmup", rep_distance_m=400, rep_seconds=480,
                        stated=_stated("rep_distance_m"))
    on_send_off = SwimSet(order=2, label="4x100 on 1:50", intent="work", reps=4, rep_distance_m=100,
                          rep_seconds=100, send_off_seconds=110, stated=_stated("rep_distance_m", "send_off_seconds"))
    assert _stored_pace(estimated, on_send_off, css=CSS_1_20) is None


def test_single_rep_work_sets_are_bouts():
    """A time trial is one rep, and it is the whole session.

    Gating bouts on rep count (rather than intent) dropped exactly the efforts
    a test session exists to measure: a CSS test's 400 m and 200 m maximals
    vanished from interval_analysis while the 4x50 primers that preceded them
    survived, so the agent read the warm-up and never saw the test.
    """
    report = SwimReport(
        text="300m easy. Time 6:30\n4x50. 45 sec. P 0:15\n400m all out. Time 5:30\n"
        "200m all out. Time 2:40\n300m easy. Time 6:00",
        css_seconds_per_100m=CSS_1_20,
        sets=[
            SwimSet(order=1, label="300m easy", intent="warmup", reps=1,
                    rep_distance_m=300, rep_seconds=390, stated=_stated("rep_distance_m", "rep_seconds")),
            SwimSet(order=2, label="4x50", intent="work", reps=4,
                    rep_distance_m=50, rep_seconds=45, rest_seconds=15,
                    stated=_stated("rep_distance_m", "rep_seconds", "rest_seconds")),
            SwimSet(order=3, label="400m all out", intent="work", reps=1,
                    rep_distance_m=400, rep_seconds=330,
                    stated=_stated("rep_distance_m", "rep_seconds")),
            SwimSet(order=4, label="200m all out", intent="work", reps=1,
                    rep_distance_m=200, rep_seconds=160,
                    stated=_stated("rep_distance_m", "rep_seconds")),
            SwimSet(order=5, label="300m easy", intent="cooldown", reps=1,
                    rep_distance_m=300, rep_seconds=360,
                    stated=_stated("rep_distance_m", "rep_seconds")),
        ],
    )
    analysis = build_interval_analysis(resolve_report(report))
    # 4x50 + the 400 + the 200 — the warm-up and cool-down stay out on intent.
    assert [len(s["bouts"]) for s in analysis["sets"]] == [4, 1, 1]
    maximals = [s["bouts"][0] for s in analysis["sets"][1:]]
    assert [(b["duration_sec"], b["distance_m"]) for b in maximals] == [(330, 400.0), (160, 200.0)]


def test_continuous_swims_are_not_work_bouts():
    """A 600 m warm-up must not become a phantom rep for the comparator."""
    analysis = build_interval_analysis(resolve_report(worked_example()))
    assert len(analysis["sets"]) == 3


def test_bout_quality_separates_stated_from_inferred():
    """Per-rep times are how coach-inferred splits arrive too, so they must not
    read as measured — an estimate marked `high` would earn the tight band and
    become eligible to anchor CSS."""
    analysis = build_interval_analysis(resolve_report(worked_example()))
    confidences = {
        s["set_order"]: {b["quality"]["output_confidence"] for b in s["bouts"]}
        for s in analysis["sets"]
    }
    assert confidences[2] == {"high"}  # 7x100 @1:23 — stated
    assert confidences[3] == {"high"}  # 3x300 @5:09 — stated
    assert confidences[1] == {"low"}   # 25s splits — the parse's estimate


# ── a set's band (WP17, WORKLOG D43) ─────────────────────────────────────────


def _alternating_set(*labels: str, reps: int = 4) -> SwimReport:
    """One work set of 50s whose effort words take turns rep by rep: with two words over four
    reps, each has two, a tie."""
    return SwimReport(
        text="made-up alternating set",
        css_seconds_per_100m=CSS_1_20,
        sets=[
            SwimSet(
                order=1, label="4x50 alternating", intent="work",
                reps=reps, rep_distance_m=50, rep_seconds=45, rest_seconds=15,
                intensity=list(labels), intensity_scope="rep",
                stated=_stated("rep_distance_m", "rep_seconds", "rest_seconds", "intensity"),
            )
        ],
    )


def _bands(report: SwimReport) -> list[str]:
    return [s["aggregates"]["dominant_band"] for s in build_interval_analysis(resolve_report(report))["sets"]]


@pytest.mark.parametrize("labels", [("easy", "hard"), ("hard", "easy")])
def test_a_tied_set_takes_the_band_seen_first(labels):
    """The band the set opened with, in either order. It was the first a Python ``set`` yielded,
    whose order string hashing changes per process: one logged swim read a different band on each
    of three runs."""
    assert _bands(_alternating_set(*labels)) == [labels[0]]


def test_a_three_way_tie_takes_the_band_seen_first():
    """The worked example's 3x4x25 easy/moderate/hard has four reps of each word."""
    assert _bands(worked_example()) == ["easy", "unknown", "easy"]


def test_an_untied_set_keeps_its_most_common_band():
    """Only a tie changes: the commonest word wins, wherever it first appears."""
    assert _bands(_alternating_set("easy", "hard", "hard", reps=3)) == ["hard"]


_BAND_PROBE = """
import json
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.transformers.swim_report import build_interval_analysis, resolve_report

report = SwimReport(
    text="made-up alternating set", css_seconds_per_100m=80.0,
    sets=[SwimSet(order=1, label="4x50 alternating", intent="work", reps=4, rep_distance_m=50, rep_seconds=45,
                  rest_seconds=15, intensity=["hard", "easy"], intensity_scope="rep",
                  stated=["rep_distance_m", "rep_seconds", "rest_seconds", "intensity"])],
)
print(json.dumps([s["aggregates"]["dominant_band"] for s in build_interval_analysis(resolve_report(report))["sets"]]))
"""


def test_a_tied_set_reads_the_same_band_under_every_hash_seed():
    """The same set transformed in two processes, as a retransform does. Under the old rule
    (``max(set(labels), key=labels.count)``) these two seeds disagreed on CPython 3.12: ``hard``
    under 0, ``easy`` under 1."""
    bands = []
    for seed in ("0", "1"):
        completed = subprocess.run(
            [sys.executable, "-c", _BAND_PROBE],
            cwd=Path(__file__).resolve().parents[2],
            env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONIOENCODING": "utf-8"},
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        bands.append(json.loads(completed.stdout.strip().splitlines()[-1]))
    assert bands == [["hard"], ["hard"]]


# ── the canonical round-trip ─────────────────────────────────────────────────


def test_canonical_round_trips():
    report = worked_example()
    rendered = to_canonical(report)
    reparsed = [canonical_to_set(line, i) for i, line in enumerate(rendered.splitlines(), start=1)]
    assert "\n".join(set_to_canonical(s) for s in reparsed) == rendered


def test_canonical_is_readable():
    lines = to_canonical(worked_example()).splitlines()
    assert lines[1] == "WORK 4x3x25m @0:23/0:21/0:19 st0:30 +paddles !easy/moderate/hard@rep"
    assert lines[3] == "WORK 7x100m @1:23 st2:00"


def test_rest_and_send_off_are_one_clock_not_two_readings():
    """"30 seconds rest" and "on 5:39" are the same set. Two samples that
    happened to write it two ways must not read as a disagreement — nor must a
    correct parse lose fidelity points for picking the other word."""
    said_rest = SwimSet(
        order=1, label="3x300 on 5:09, 30 sec rest", intent="work",
        reps=3, rep_distance_m=300, rep_seconds=309, rest_seconds=30,
    )
    said_send_off = said_rest.model_copy(
        update={"rest_seconds": None, "send_off_seconds": 339}
    )
    assert set_to_canonical(said_rest) == set_to_canonical(said_send_off)


def test_rest_stands_alone_when_no_rep_time_makes_it_a_send_off():
    """Nothing to add it to, so folding it would invent a clock the athlete
    never gave."""
    unresolvable = SwimSet(
        order=1, label="3x300, 30 sec rest", intent="work",
        reps=3, rep_distance_m=300, rest_seconds=30,
    )
    assert "r30" in set_to_canonical(unresolvable)


def test_a_send_off_absorbs_a_rest_written_beside_it():
    """`resolve_set` derives rest from the send-off and never reads
    `rest_seconds` once one is present, so rendering both puts a number in the
    athlete's read-back that changes nothing. It also split k-sample agreement:
    samples that agreed on the send-off differed on whether to spell the rest
    out, and every one of those splits became a question about nothing."""
    both = SwimSet(
        order=1, label="4x200 on 3:10", intent="work",
        reps=4, rep_distance_m=200, rep_seconds=160,
        send_off_seconds=190, rest_seconds=30,
    )
    send_off_only = both.model_copy(update={"rest_seconds": None})
    assert set_to_canonical(both) == set_to_canonical(send_off_only)
    assert "r30" not in set_to_canonical(both)


def _rests(s: SwimSet) -> list[float]:
    return [rep.rest_after_s for rep in resolve_set(s, None).reps]


def test_per_rep_times_with_a_rest_keep_the_rest_and_fold_into_no_send_off():
    """With a time per rep and a stated rest, each rep's clock is its time plus the rest: there is
    no single send-off (E-S138). Before, the slowest time plus the rest became ``st2:10``, and the
    read-back's reps rested 40 and 30 s instead of 20."""
    ladder = SwimSet(
        order=1, label="3x100 holding 1:30, 1:40, 1:50, 20 sec rest", intent="work",
        reps=3, rep_distance_m=100, rep_seconds_each=[90, 100, 110], rest_seconds=20, break_after_seconds=45,
    )
    line = set_to_canonical(ladder)
    assert line == "WORK 3x100m @1:30/1:40/1:50 r20"
    assert _rests(ladder) == [20.0, 20.0, 45.0]
    assert _rests(canonical_to_set(line, 1)) == [20.0, 20.0, 0.0]
    assert describe_canonical(line) == "3 × 100 m holding 1:30/1:40/1:50 20 s rest"


def test_one_rep_time_or_equal_per_rep_times_fold_a_rest_into_the_send_off():
    one = SwimSet(order=1, label="3x100 on 1:30, 20 sec rest", intent="work",
                  reps=3, rep_distance_m=100, rep_seconds=90, rest_seconds=20)
    equal = one.model_copy(update={"rep_seconds": None, "rep_seconds_each": [90, 90, 90]})
    assert set_to_canonical(one) == "WORK 3x100m @1:30 st1:50"
    assert set_to_canonical(equal) == "WORK 3x100m @1:30/1:30/1:30 st1:50"
    assert _rests(canonical_to_set(set_to_canonical(equal), 1)) == [20.0, 20.0, 0.0]


def test_a_lone_intensity_label_renders_one_scope_whatever_was_declared():
    """`intensity_for` short-circuits on a single label, so "rep" and "set"
    scope are the same session. Rendering the difference made an exact
    structural comparison fail on a distinction with no downstream effect."""
    as_rep = SwimSet(
        order=1, label="4x50 sprint", intent="work", reps=4, rep_distance_m=50,
        rep_seconds=32, intensity=["sprint"], intensity_scope="rep",
    )
    as_set = as_rep.model_copy(update={"intensity_scope": "set"})
    assert set_to_canonical(as_rep) == set_to_canonical(as_set)
    assert set_to_canonical(as_rep).endswith("!sprint@set")


# ── the agreement form: what k-sample voting is allowed to see ───────────────


def test_agreement_ignores_a_time_the_athlete_never_gave():
    """Two coach-grade guesses at an untimed warm-up are both correct under the
    error budget, and the athlete cannot adjudicate between them — they did not
    time it, which is why it was inferred. Comparing them made SAMPLES_DISAGREED
    fire on every parse in the corpus, so no report could ever be auto-accepted
    and every real ask arrived buried in noise."""
    guessed_12_00 = SwimSet(
        order=1, label="600 warm up", intent="warmup",
        reps=1, rep_distance_m=600, rep_seconds=720,
    )
    guessed_11_30 = guessed_12_00.model_copy(update={"rep_seconds": 690})
    assert set_to_agreement_form(guessed_12_00) == set_to_agreement_form(guessed_11_30)
    # ...while the canonical form, which the athlete confirms, keeps the number.
    assert set_to_canonical(guessed_12_00) != set_to_canonical(guessed_11_30)


def test_agreement_still_sees_a_time_the_athlete_did_give():
    """The licence to ignore a difference comes from the value being a guess. A
    stated pace is the number that reaches load and CSS, so two samples reading
    it differently is exactly the disagreement worth surfacing."""
    read_1_23 = SwimSet(
        order=1, label="7x100 avg 1:23", intent="work", reps=7, rep_distance_m=100,
        rep_seconds=83, stated=_stated("rep_seconds", "rep_distance_m"),
    )
    read_1_43 = read_1_23.model_copy(update={"rep_seconds": 103})
    assert set_to_agreement_form(read_1_23) != set_to_agreement_form(read_1_43)


def _kick() -> SwimSet:
    return SwimSet(
        order=1, label="6x50 kick with board, 15 sek pause", intent="work",
        reps=6, rep_distance_m=50, rep_seconds=55, rest_seconds=15,
        stroke="kick", equipment=["board"],
        stated=_stated("rep_distance_m", "rest_seconds", "stroke", "equipment"),
    )


def _primer() -> SwimSet:
    return SwimSet(
        order=1, label="6x25 @0:19, start 0:35", intent="work",
        reps=6, rep_distance_m=25, rep_seconds=19, send_off_seconds=35,
        stated=_stated("rep_distance_m", "rep_seconds", "send_off_seconds"),
    )


def _easy_200(**update) -> SwimSet:
    base = SwimSet(
        order=1, label="200 easy", intent="cooldown",
        reps=1, rep_distance_m=200, rep_seconds=240,
        intensity=["easy"], intensity_scope="set",
        stated=_stated("rep_distance_m", "intensity"),
    )
    return base.model_copy(update=update)


def _pull_300(**update) -> SwimSet:
    base = SwimSet(
        order=1, label="300 pull", intent="work",
        reps=1, rep_distance_m=300, rep_seconds=300, stroke="pull",
        stated=_stated("rep_distance_m", "stroke"),
    )
    return base.model_copy(update=update)


def _max_400(**update) -> SwimSet:
    base = SwimSet(
        order=1, label="400m all out. Time 5:28", intent="work",
        reps=1, rep_distance_m=400, rep_seconds=328,
        intensity=["race"], intensity_scope="set",
        stated=_stated("rep_distance_m", "rep_seconds", "intensity"),
    )
    return base.model_copy(update=update)


# Every pair below is two samples of one parse that split in the live eval at the
# production setting (Muse Spark, xhigh, k=3; 2026-09-25) and became an
# athlete-facing SAMPLES_DISAGREED. None differs in anything the athlete wrote as
# a number or a structure.
CLASSIFICATION_TRIVIA = {
    # The intent code is the model's classification; the athlete never states it.
    "work-vs-technique": (_kick(), _kick().model_copy(update={"intent": "technique"})),
    "work-vs-warmup": (_primer(), _primer().model_copy(update={"intent": "warmup"})),
    "cooldown-vs-recovery": (_easy_200(), _easy_200(intent="recovery")),
    # Does "pull" state a buoy? One sample said so, one did not.
    "buoy-marked-by-one": (
        _pull_300(),
        _pull_300(equipment=["pull_buoy"], stated=_stated("rep_distance_m", "stroke", "equipment")),
    ),
    # Does "200 easy" state an intensity? Same split, on a different field.
    "effort-marked-by-one": (
        _easy_200(rep_seconds=240, stated=_stated("rep_distance_m", "rep_seconds", "intensity")),
        _easy_200(rep_seconds=240, intensity=[], intensity_scope=None,
                  stated=_stated("rep_distance_m", "rep_seconds")),
    ),
    # Both samples marked it stated and still disagreed: over which word of a
    # closed vocabulary the athlete's own word maps to.
    "all-out-as-race-vs-sprint": (_max_400(), _max_400(intensity=["sprint"])),
    "im-vs-mixed": (
        _primer().model_copy(update={"stroke": "im", "stated": [*_primer().stated, "stroke"]}),
        _primer().model_copy(update={"stroke": "mixed", "stated": [*_primer().stated, "stroke"]}),
    ),
}


@pytest.mark.parametrize("pair", CLASSIFICATION_TRIVIA.values(), ids=CLASSIFICATION_TRIVIA.keys())
def test_classification_never_splits_agreement(pair):
    """Intent, stroke, equipment and effort labels are how a sample CLASSIFIED
    the athlete's words, not the words themselves, and nothing the athlete could
    settle rides on them: the load, the rep structure and the timing come out
    identical either way (the gate's own rule — an ambiguity is asked only when
    the readings differ in load or in structure). Comparing them made
    SAMPLES_DISAGREED the reason for most drafts, and an intent-only split
    offered two options that read identically, since the options are described
    without an intent and `apply_choice` never applies one."""
    first, second = pair
    assert set_to_agreement_form(first) == set_to_agreement_form(second)
    # ...while the canonical form, which the athlete confirms, keeps every word.
    assert set_to_canonical(first) != set_to_canonical(second)


def test_a_one_rep_round_is_not_a_nesting():
    """`resolve_set` flattens rounds x reps into one run of reps with a uniform
    rest, so 2 rounds of 1 x 50 is 2 x 50 — one swim, written two ways, and the
    samples split on which way to write it."""
    as_rounds = SwimSet(
        order=1, label="50 easy", intent="recovery", rounds=2, reps=1, rep_distance_m=50,
    )
    as_reps = as_rounds.model_copy(update={"rounds": 1, "reps": 2})
    assert set_to_agreement_form(as_rounds) == set_to_agreement_form(as_reps)


GENUINE_DISAGREEMENTS = {
    # A block's per-100 send-off, carried onto the set by one sample and not
    # the other: the number is the athlete's, and the eval scores it.
    "stated-send-off-dropped": (
        SwimSet(order=1, label="300 pull", intent="work", reps=1, rep_distance_m=300,
                rep_seconds=279, send_off_seconds=330,
                stated=_stated("rep_distance_m", "rep_seconds", "send_off_seconds")),
        SwimSet(order=1, label="300 pull", intent="work", reps=1, rep_distance_m=300,
                rep_seconds=279, stated=_stated("rep_distance_m", "rep_seconds")),
    ),
    "rep-count": (_kick(), _kick().model_copy(update={"reps": 8})),
    "distance": (_kick(), _kick().model_copy(update={"rep_distance_m": 25})),
    "stated-rest": (_kick(), _kick().model_copy(update={"rest_seconds": 20})),
    # Load-neutral but structurally different: 4 rounds of 3 and 3 rounds of 4
    # draw a different set-table and align differently against a plan.
    "nesting": (
        SwimSet(order=1, label="3x4x25", intent="work", rounds=4, reps=3, rep_distance_m=25),
        SwimSet(order=1, label="3x4x25", intent="work", rounds=3, reps=4, rep_distance_m=25),
    ),
}


@pytest.mark.parametrize("pair", GENUINE_DISAGREEMENTS.values(), ids=GENUINE_DISAGREEMENTS.keys())
def test_agreement_still_sees_structure_and_stated_numbers(pair):
    """What the athlete wrote as a number or a structure is exactly what a
    split should still ask about."""
    first, second = pair
    assert set_to_agreement_form(first) != set_to_agreement_form(second)


# ── the failure modes that actually protect the feature ──────────────────────


def test_overrun_blocks_but_a_short_session_does_not():
    """The reconciliation is one-directional on purpose: dead time is normal,
    swimming more than the stated total is a misread."""
    report = worked_example()
    doubled = [
        s.model_copy(update={"rep_seconds": s.rep_seconds * 2 if s.rep_seconds else None})
        for s in report.sets
    ]
    overrun = report.model_copy(update={"sets": doubled})
    assert any(f.code == "OVERRUNS_ENVELOPE" for f in run_gate(overrun).blocking)
    lots_of_deck_time = report.model_copy(update={"total_minutes": 75})
    assert run_gate(lots_of_deck_time).blocking == []


def test_unit_slip_on_a_stated_work_pace_blocks():
    """`Avg pace 1:23` attached to a 25 instead of a 100 — a 4× error that reads
    perfectly fluently and that no model can feel."""
    report = worked_example()
    slipped = report.model_copy(
        update={
            "sets": [
                s.model_copy(update={"rep_distance_m": 25}) if s.order == 4 else s
                for s in report.sets
            ]
        }
    )
    codes = {f.code for f in run_gate(slipped).blocking}
    assert "PACE_IMPLAUSIBLE" in codes


def _with_rep_seconds(report: SwimReport, order: int, seconds: float) -> SwimReport:
    return report.model_copy(
        update={
            "sets": [
                s.model_copy(update={"rep_seconds": seconds, "rep_seconds_each": None})
                if s.order == order
                else s
                for s in report.sets
            ]
        }
    )


def test_an_out_of_band_inferred_pace_that_moves_no_load_only_informs():
    """The wide inferred band exists so nobody is nagged about easy swimming.
    A 50 m recovery mis-timed on the SLOW side (3:00 for 50 m, 0.22 × CSS) cannot
    move a 42 TSS session enough to matter, and interrupting for it would train
    the athlete to tap past the flag that does."""
    silly = _with_rep_seconds(worked_example(), 3, 180)
    flags = [f for f in run_gate(silly).flags if f.code == "PACE_IMPLAUSIBLE"]
    assert flags and all(f.severity == "info" for f in flags)


def test_a_fast_out_of_band_inferred_pace_on_a_short_rep_is_asked_under_the_cube():
    """The same 50 m recovery mis-timed on the FAST side (21 s, 1.9 × CSS) was
    `info` under the squared model — 2.5 % of a 51 TSS session. Cubed, a rep at
    the 1.85 cap carries 6.3 × the per-second load of CSS pace, so believing it
    moves ~7 % of the session: past LOAD_IMPACT_FRACTION, and the gate asks.
    The rule did not change; the leverage of a fast pace did."""
    silly = _with_rep_seconds(worked_example(), 3, 21)
    result = run_gate(silly)
    flags = [f for f in result.flags if f.code == "PACE_IMPLAUSIBLE"]
    assert flags and all(f.severity == "ask" for f in flags)


def test_an_out_of_band_inferred_pace_that_moves_load_is_asked():
    """The counterpart, and the one that was wrong: provenance chooses the BAND,
    not the severity. Spending it twice let an impossible pace through as `info`
    purely because the model — rather than the athlete — supplied it."""
    silly = _with_rep_seconds(worked_example(), 1, 3000)  # a 600 m warm-up in 50 min
    result = run_gate(silly)
    assert "PACE_IMPLAUSIBLE" in {f.code for f in result.asks}
    assert not result.clean


def test_a_changed_pace_that_asked_still_asks_though_the_load_shown_cannot_move():
    """The load shown is the clock's alone, so the ask rests on the pace-weighted measure:
    on the flat load a misread pace would never be worth a question."""
    report = worked_example()
    for order, seconds in ((1, 3000), (3, 21)):  # the two paces above that ask
        result = run_gate(_with_rep_seconds(report, order, seconds))
        assert "PACE_IMPLAUSIBLE" in {f.code for f in result.asks}
        assert result.estimated_tss == run_gate(report).estimated_tss == swim_load(report.total_minutes * 60.0)


def test_an_impossible_continuous_swim_never_reaches_load_unchallenged():
    """The live-eval regression: "2000 straight swim, steady" came back parsed as
    2000 m in 2:30 — 11.7x CSS speed — and scored 573.6 TSS while the gate called
    the session clean. More load than an Ironman, from five words of text, with
    nothing raised. Two independent defences now, because the flag and the number
    have different half-lives: the athlete is asked, AND the gate's measure is bounded.
    Its load never reads the pace: the flat rate on the stated total, none here."""
    report = SwimReport(
        text="2000 straight swim, steady",
        css_seconds_per_100m=88.0,
        sets=[
            SwimSet(
                order=1, label="2000 straight swim, steady", intent="work",
                reps=1, rep_distance_m=2000, rep_seconds=150,
                intensity=["moderate"], intensity_scope="set",
                stated=_stated("rep_distance_m"),
            )
        ],
    )
    result = run_gate(report)
    assert "PACE_IMPLAUSIBLE" in {f.code for f in result.asks}
    assert not result.clean
    assert pace_weighted_measure(report, resolve_report(report)) < 100
    assert result.estimated_tss is None


def test_the_load_cap_matches_the_widest_plausible_band():
    """The estimator's cap and the gate's widest band are one decision in two
    files. Drift means either the gate flags loads the estimator already honoured,
    or the estimator honours a ratio the gate calls impossible."""
    from traen.analytics.swim_report_gate import EQUIPMENT_BAND_SLACK, INFERRED_SPEED_BAND
    from traen.transformers.swim_report import MAX_PLAUSIBLE_SPEED_RATIO

    assert MAX_PLAUSIBLE_SPEED_RATIO == pytest.approx(INFERRED_SPEED_BAND[1] + EQUIPMENT_BAND_SLACK)


def _all_out(distance: float, seconds: float, send_off: float) -> SwimReport:
    """Eight max efforts, every number stated, at a CSS of 2:00 per 100 m."""
    label = f"8x{distance:g} all out @{seconds:g}s on {send_off:g}s"
    return SwimReport(
        text=label,
        css_seconds_per_100m=120.0,
        sets=[
            SwimSet(
                order=1, label=label, intent="work", reps=8, rep_distance_m=distance,
                rep_seconds=seconds, send_off_seconds=send_off,
                intensity=["sprint"], intensity_scope="set",
                stated=_stated("rep_distance_m", "rep_seconds", "send_off_seconds", "intensity"),
            )
        ],
    )


@pytest.mark.parametrize(("distance", "seconds"), [(25, 18), (50, 37)])
def test_a_short_rep_at_sprint_speed_is_not_refused(distance, seconds):
    """25 m in 18 s at CSS 2:00 is 1.67 x CSS speed: past the stated band's 1.55,
    and an ordinary sprint off a push. A rep of 50 m or less is held to the widest
    plausible band, the load model's own cap (WP13)."""
    result = run_gate(_all_out(distance, seconds, 60))
    assert "PACE_IMPLAUSIBLE" not in {f.code for f in result.flags}
    assert result.clean


def test_a_longer_rep_at_that_speed_is_still_the_slip_the_band_catches():
    result = run_gate(_all_out(100, 72, 120))  # 100 m at 1.67 x CSS speed
    assert "PACE_IMPLAUSIBLE" in {f.code for f in result.blocking}


def test_a_short_rep_past_the_widest_band_is_still_refused():
    result = run_gate(_all_out(25, 15, 60))  # 2.0 x CSS speed, past MAX_PLAUSIBLE_SPEED_RATIO
    assert "PACE_IMPLAUSIBLE" in {f.code for f in result.blocking}


def test_a_written_out_swim_that_misses_a_stated_distance_gates_as_before():
    """The distance check belongs to the fill (WP13): a written-out swim whose sets
    do not add up to a total distance the athlete also wrote is gated as it was."""
    report = worked_example().model_copy(update={"total_distance_m": 3000})  # the sets swim 2800 m
    result = run_gate(report)
    assert "TOTAL_DISTANCE_UNMET" not in {f.code for f in result.flags}
    assert result.clean


def test_send_off_below_work_blocks():
    report = worked_example()
    inverted = report.model_copy(
        update={
            "sets": [
                s.model_copy(update={"send_off_seconds": 60}) if s.order == 4 else s
                for s in report.sets
            ]
        }
    )
    assert any(f.code == "SEND_OFF_BELOW_WORK" for f in run_gate(inverted).blocking)


def test_large_dead_time_asks_about_a_missed_set():
    report = worked_example().model_copy(update={"total_minutes": 90})
    asks = {f.code for f in run_gate(report).asks}
    assert "LARGE_DEAD_TIME" in asks


def _written_out_with_breaks(minutes: int) -> SwimReport:
    """The worked example, every set written out, with breaks mentioned and no
    length given: the fill hands them whatever time the sets leave."""
    from traen.analytics.swim_fill import fill_report

    return fill_report(worked_example().model_copy(update={"breaks": True, "total_minutes": minutes}))


def test_breaks_that_fill_a_large_share_still_ask_about_a_missed_set():
    """D36: a set the athlete never wrote down would vanish into breaks the fill
    sized, so past the share at which dead time is asked about, the breaks are
    asked about the same way. 53:39 swum in a stated 90 min leaves 36:21."""
    filled = _written_out_with_breaks(90)
    assert sum(s.break_after_seconds or 0 for s in filled.sets) == pytest.approx(2181, abs=1)
    result = run_gate(filled)
    assert result.dead_time_seconds == 0
    (ask,) = [f for f in result.asks if f.code == "LARGE_DEAD_TIME"]
    assert ask.message == "the breaks fill 36:21 of the session — was there a set you didn't write down?"


def test_breaks_under_that_share_do_not_ask():
    result = run_gate(_written_out_with_breaks(60))  # 6:21 of breaks in an hour
    assert "LARGE_DEAD_TIME" not in {f.code for f in result.flags}
    assert result.clean


@pytest.mark.parametrize("minutes", [60, 75, 90])
def test_breaks_are_asked_about_exactly_where_dead_time_would_be(minutes):
    """The same threshold and the same question, whether the time the sets leave
    is dead time or breaks the fill sized."""
    as_dead_time = run_gate(worked_example().model_copy(update={"total_minutes": minutes}))
    as_breaks = run_gate(_written_out_with_breaks(minutes))
    assert {f.code for f in as_dead_time.asks} == {f.code for f in as_breaks.asks}


def test_breaks_and_dead_time_count_together_and_are_named_apart():
    """Sized breaks beside real dead time (a report built by hand: the fill leaves
    only its rounding): each is named, and together they meet the threshold."""
    report = worked_example().model_copy(update={"total_minutes": 90})
    first = report.sets[0].model_copy(update={"break_after_seconds": 600.0, "estimated": ["break_after_seconds"]})
    report = report.model_copy(update={"sets": [first, *report.sets[1:]]})
    (ask,) = [f for f in run_gate(report).asks if f.code == "LARGE_DEAD_TIME"]
    assert ask.message == (
        "the breaks fill 10:00 of the session and 26:21 is unaccounted for — was there a set you didn't write down?"
    )


def test_dead_time_alone_keeps_its_question_word_for_word():
    result = run_gate(worked_example().model_copy(update={"total_minutes": 90}))
    (ask,) = [f for f in result.asks if f.code == "LARGE_DEAD_TIME"]
    assert ask.message == "36:21 of the session is unaccounted for — was there a set you didn't write down?"


def test_non_monotone_efforts_are_questioned():
    """A 'hard' rep slower than the 'easy' one means the labels or the times
    were mismatched."""
    report = worked_example()
    scrambled = report.model_copy(
        update={
            "sets": [
                s.model_copy(update={"rep_seconds_each": [19, 21, 23]}) if s.order == 2 else s
                for s in report.sets
            ]
        }
    )
    assert any(f.code == "INTENSITY_NOT_MONOTONE" for f in run_gate(scrambled).asks)


CSS_1_40 = 100.0  # seconds per 100 m


def _effort_ladder(labels: list[str], seconds: list[float]) -> SwimReport:
    """One set of 100s, a label and a time per rep, nothing else to question."""
    ladder = SwimSet(
        order=1, label="100s at mixed efforts", intent="work", reps=len(labels), rep_distance_m=100,
        rep_seconds_each=seconds, rest_seconds=20, intensity=labels, intensity_scope="rep",
        stated=_stated("rep_distance_m", "rep_seconds_each", "rest_seconds", "intensity"),
    )
    return SwimReport(text="synthetic", pool_length_m=25, css_seconds_per_100m=CSS_1_40, sets=[ladder])


def _order_questions(report: SwimReport) -> list[ParseFlag]:
    return [f for f in run_gate(report).flags if f.code == "INTENSITY_NOT_MONOTONE"]


def test_the_effort_ranks_are_the_fallback_tables_dense_speed_order():
    """recovery < easy < moderate < threshold = hard = race < sprint (E-S145, E-S162): one order,
    read by the gate's effort check and the fill."""
    assert EFFORT_RANK == {"recovery": 0, "easy": 1, "moderate": 2, "threshold": 3, "hard": 3, "race": 3,
                           "sprint": 4}


@pytest.mark.parametrize("label", ["threshold", "hard", "race"])
def test_an_untimed_100_at_a_css_effort_reads_the_css_pace(label):
    """At CSS 1:40 an untimed 100 m reads 1:40 for each (E-S162). Before, hard read 1:35 and race
    1:38, faster than CSS on no source."""
    untimed = SwimSet(order=1, label=f"4x100 {label}", intent="work", reps=4, rep_distance_m=100,
                      rest_seconds=20, intensity=[label], intensity_scope="set")
    assert [rep.duration_s for rep in resolve_set(untimed, CSS_1_40).reps] == [100.0] * 4


@pytest.mark.parametrize(
    ("labels", "seconds"),
    [
        (["hard", "hard", "race", "race"], [92, 92, 90, 90]),
        (["race", "race", "hard", "hard"], [90, 90, 92, 92]),
        (["threshold", "hard"], [88, 92]),
        (["hard", "threshold"], [92, 88]),
    ],
    ids=["hard-then-race", "race-then-hard", "threshold-then-hard", "hard-then-threshold"],
)
def test_labels_read_at_css_share_one_rank_and_their_order_is_never_questioned(labels, seconds):
    """Threshold, hard and race all read at CSS and no source orders them (E-S145, E-S162). Before,
    the gate ranked threshold < race < hard, so a race or threshold rep faster than a hard one
    read as mislabelled."""
    assert _order_questions(_effort_ladder(labels, seconds)) == []


def test_an_easy_rep_faster_than_a_hard_one_is_still_questioned():
    assert len(_order_questions(_effort_ladder(["easy", "hard"], [90, 100]))) == 1
    assert len(_order_questions(_effort_ladder(["easy", "race", "hard"], [89, 90, 92]))) == 1


# ── severity is computed, not asserted ───────────────────────────────────────


def test_nesting_ambiguity_asks_because_structure_differs():
    """4x3 and 3x4 land within 0.3 TSS of each other, so load says don't ask —
    but they draw a different set-table, so structure says ask once."""
    report = worked_example()
    flagged = report.model_copy(
        update={
            "flags": [
                ParseFlag(
                    code="AMBIGUOUS_REPEAT_NESTING",
                    set_order=2,
                    severity="info",  # the model's guess, which the gate overrides
                    message="3x4x25 could be 3 rounds of 4 or 4 rounds of 3",
                )
            ]
        }
    )
    result = run_gate(flagged)
    nesting = [f for f in result.flags if f.code == "AMBIGUOUS_REPEAT_NESTING"]
    assert nesting and nesting[0].severity == "ask"


def test_load_neutral_ambiguity_is_downgraded_to_info():
    """An intensity-scope flip over a uniform set changes nothing measurable, so
    it must not cost the athlete a tap."""
    report = worked_example()
    flagged = report.model_copy(
        update={
            "flags": [
                ParseFlag(
                    code="AMBIGUOUS_INTENSITY_PATTERN",
                    set_order=6,  # 3x300, one label — round and rep scope agree
                    severity="ask",  # the model over-asked; the gate corrects it
                    message="is 'easy' per round or for the set?",
                )
            ]
        }
    )
    result = run_gate(flagged)
    pattern = [f for f in result.flags if f.code == "AMBIGUOUS_INTENSITY_PATTERN"]
    assert pattern and pattern[0].severity == "info"


def test_clean_parse_is_auto_acceptable():
    assert run_gate(worked_example()).clean


# ── the last-resort fallback ─────────────────────────────────────────────────


def test_a_set_with_no_time_still_resolves_from_css():
    """If the model declines to infer, the transform must still be total — and
    the result flagged as an estimate rather than silently trusted."""
    report = worked_example()
    timeless = report.model_copy(
        update={
            "sets": [
                s.model_copy(update={"rep_seconds": None, "stated": []}) if s.order == 1 else s
                for s in report.sets
            ]
        }
    )
    result = run_gate(timeless)
    warmup = next(rs for rs in result.resolved if rs.order == 1)
    assert warmup.work_seconds > 0
    assert any(f.code == "PACE_NOT_STATED" and f.set_order == 1 for f in result.flags)


def test_no_css_means_no_invented_load():
    report = worked_example().model_copy(update={"css_seconds_per_100m": None})
    assert pace_weighted_measure(report, resolve_report(report)) is None


# ── answering an ask ─────────────────────────────────────────────────────────


def _contested() -> SwimReport:
    """A report whose second set is the one the samples split on."""
    return SwimReport(
        text="600 wu\n3x4x25 easy/moderate/hard with paddles\n7x100 st 2:00 avg 1:23",
        css_seconds_per_100m=CSS_1_20,
        sets=[
            SwimSet(order=1, label="600 wu", intent="warmup",
                    reps=1, rep_distance_m=600, rep_seconds=720),
            SwimSet(order=2, label="3x4x25 easy/moderate/hard with paddles", intent="work",
                    rounds=3, reps=4, rep_distance_m=25, rep_seconds=21,
                    equipment=["paddles"], intensity=["easy", "moderate", "hard"],
                    intensity_scope="round", stated=_stated("intensity", "equipment")),
            SwimSet(order=3, label="7x100 st 2:00 avg 1:23", intent="work",
                    reps=7, rep_distance_m=100, rep_seconds=83, send_off_seconds=120,
                    stated=_stated("rep_seconds", "send_off_seconds")),
        ],
    )


def test_choosing_a_reading_applies_it_to_that_set_only():
    report = _contested()
    chosen = apply_choice(
        report, 2, "WORK 4x3x25m +paddles !easy/moderate/hard@rep"
    )
    swapped = chosen.sets[1]
    assert (swapped.rounds, swapped.reps) == (4, 3)
    assert swapped.intensity_scope == "rep"
    # Everything else is untouched — an answer is about one set.
    assert chosen.sets[0] == report.sets[0]
    assert chosen.sets[2] == report.sets[2]


def test_choosing_a_reading_keeps_the_times_it_does_not_mention():
    """The options come from the agreement form, which carries a time only when
    the athlete stated one. Treating an absent time as "clear it" would empty
    the session's load on a tap."""
    report = _contested()
    chosen = apply_choice(report, 2, "WORK 4x3x25m +paddles !easy/moderate/hard@rep")
    assert chosen.sets[1].rep_seconds == 21  # the parser's estimate survives

    # A stated time in the chosen reading DOES win.
    revised = apply_choice(report, 3, "WORK 7x100m @1:41 st2:00")
    assert revised.sets[2].rep_seconds == 101


def test_choosing_a_reading_that_changes_the_dimensions_drops_stale_per_rep_times():
    """`rep_seconds_each` is sized against the repeat dimensions, so a reading
    that changes them cannot keep it — and `model_copy` would not have noticed,
    which is why this goes back through validation."""
    report = _contested()
    with_each = report.sets[1].model_copy(update={"rep_seconds_each": [23.0, 21.0, 19.0, 20.0]})
    report = report.model_copy(update={"sets": [report.sets[0], with_each, report.sets[2]]})

    chosen = apply_choice(report, 2, "WORK 4x3x25m +paddles !easy/moderate/hard@rep")
    assert chosen.sets[1].rep_seconds_each is None


def test_choosing_a_reading_keeps_the_classification_it_does_not_name():
    """A disagreement's options carry structure and stated numbers only — the
    agreement form never compares classification, so it never offers one. An
    answer about the rep count must not reset the kick to free or drop the board
    because the option did not repeat them."""
    kick = _kick().model_copy(update={"order": 2, "intensity": ["easy"], "intensity_scope": "set"})
    report = _contested().model_copy(update={"sets": [_contested().sets[0], kick]})

    chosen = apply_choice(report, 2, "WORK 8x50m r15")
    answered = chosen.sets[1]
    assert answered.reps == 8
    assert answered.stroke == "kick"
    assert answered.equipment == ["board"]
    assert answered.intensity == ["easy"]


def test_choosing_the_same_swim_written_another_way_changes_nothing():
    """The options fold a one-rep round away (2 rounds of 1 x 100 IS 2 x 100),
    so picking the reading that already won must leave the set exactly as it
    was — including the per-round times its own encoding was sized against."""
    folded = SwimSet(
        order=2, label="2x(100 easy)", intent="recovery",
        rounds=2, reps=1, rep_distance_m=100, rep_seconds_each=[120.0],
    )
    report = _contested().model_copy(update={"sets": [_contested().sets[0], folded]})

    chosen = apply_choice(report, 2, "EZ 2x100m")
    assert chosen.sets[1] == folded


def test_an_unreadable_choice_is_refused_rather_than_guessed():
    with pytest.raises(ValueError):
        apply_choice(_contested(), 2, "whatever the athlete tapped")


def test_options_are_described_in_words_not_notation():
    """Nobody can pick between two strings of canonical shorthand. The phrase is
    what makes the tap a choice about the swim."""
    described = describe_canonical("WORK 3x4x25m +paddles !easy/moderate/hard@round")
    assert described == "3 × 4 × 25 m · paddles · easy/moderate/hard each round"

    assert describe_canonical("WORK 7x100m @1:23 st2:00") == "7 × 100 m holding 1:23 on 2:00"
    assert describe_canonical("WU 600m") == "600 m"
    # An option that will not parse still reaches the athlete as itself.
    assert describe_canonical("not canonical at all") == "not canonical at all"


def test_a_recovery_set_is_typed_recovery_like_a_devices_easy_lap_between_work():
    """An easy swim between two work sets is the athlete's recovery: its lap is typed ``recovery``, as the
    split classifier types a device's easy lap between work laps, and as a wall rest already is. It was
    typed ``work``, and a work-split reader took it for one."""
    report = SwimReport(
        text="300 warm-up, 4x75 on 1:40, 150 easy, 6x50 on 1:05, 250 down", pool_length_m=25, total_minutes=30,
        css_seconds_per_100m=CSS_1_20, confirmed=True,
        sets=[
            SwimSet(order=1, label="300 warm-up", intent="warmup", rep_distance_m=300, rep_seconds=330,
                    stated=_stated("rep_distance_m")),
            SwimSet(order=2, label="4x75 on 1:40", intent="work", reps=4, rep_distance_m=75, rep_seconds=70,
                    send_off_seconds=100, stated=_stated("rep_distance_m", "send_off_seconds")),
            SwimSet(order=3, label="150 easy", intent="recovery", rep_distance_m=150, rep_seconds=190,
                    intensity=["easy"], stated=_stated("rep_distance_m", "intensity")),
            SwimSet(order=4, label="6x50 on 1:05", intent="work", reps=6, rep_distance_m=50, rep_seconds=47,
                    send_off_seconds=65, stated=_stated("rep_distance_m", "send_off_seconds")),
            SwimSet(order=5, label="250 down", intent="cooldown", rep_distance_m=250, rep_seconds=290,
                    stated=_stated("rep_distance_m")),
        ],
    )
    splits = build_splits(resolve_report(report))
    swum = [(s.split_type, s.distance_meters) for s in splits if s.distance_meters]
    assert swum == [("warmup", 300), *[("work", 75)] * 4, ("recovery", 150), *[("work", 50)] * 6, ("cooldown", 250)]
    assert {s.split_type for s in splits if s.distance_meters is None} == {"recovery"}
