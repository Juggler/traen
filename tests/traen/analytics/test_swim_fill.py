"""The swim fill — a vague description completed to meet its stated totals (WP13).

No model, no database: every report is built by hand, with synthetic text and
numbers. The properties the fill is held to are the ones the athlete relies on:
the stated totals are met, the athlete's own numbers never move, every filled
pace sits inside its band, every filled number says so, and the same input
always gives the same sets. A fully written-out swim is never touched.
"""

from __future__ import annotations

import pytest

from traen.analytics.swim_fill import (
    COUNT_FOR_WORD,
    EASY_ZONE_TOP,
    FILL_VERSION,
    fill_report,
    needs_fill,
    planned_pool_m,
    unfill_report,
)
from traen.analytics.swim_report_gate import INFERRED_SPEED_BAND, run_gate
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.swim_load import swim_load
from traen.transformers.swim_report import (
    MAX_PLAUSIBLE_SPEED_RATIO,
    REST_SPEED_RATIO,
    SWIM_LOAD_EXPONENT,
    pace_weighted_measure,
    resolve_report,
)

CSS = 120.0  # 2:00 per 100 m: slow enough that a 25 m sprint is far past 1.55 x its speed
CSS_SPEED = 100.0 / CSS

#: Every number the fill may supply, and what each was before the fill.
FILLABLE = ("reps", "rep_distance_m", "rep_seconds", "rep_seconds_each", "rest_seconds", "break_after_seconds")


def _report(sets: list[SwimSet], **fields) -> SwimReport:
    base = dict(
        text="synthetic vague swim",
        pool_length_m=25,
        css_seconds_per_100m=CSS,
        sets=sets,
    )
    base.update(fields)
    return SwimReport.model_validate(base)


def _sprints(order: int = 1, **update) -> SwimSet:
    """Many short max efforts, the rep time stated, the count only a word."""
    base = dict(
        order=order, label="lots of 25s flat out, roughly 18 sec each", intent="work",
        reps=1, count_word="many", rep_distance_m=25, rep_seconds=18,
        intensity=["sprint"], intensity_scope="set",
        stated=["rep_distance_m", "rep_seconds", "intensity"],
    )
    base.update(update)
    return SwimSet.model_validate(base)


def _easy_open(order: int = 2, **update) -> SwimSet:
    """Easy swimming with neither a distance nor a time."""
    base = dict(
        order=order, label="easy swimming for the rest", intent="recovery",
        intensity=["easy"], intensity_scope="set", stated=["intensity"],
    )
    base.update(update)
    return SwimSet.model_validate(base)


def _vague(**fields) -> SwimReport:
    """Shaped like the description WP13 exists for, every number invented: many
    25 m max efforts with a rep time, easy swimming with no distance, breaks with
    no length, and both totals stated."""
    base = dict(
        text="lots of 25s flat out, roughly 18 sec each, easy swimming for the rest, a few breaks. "
        "1800 m, 60 min total",
        total_minutes=60, total_distance_m=1800, breaks=True,
    )
    base.update(fields)
    return _report([_sprints(), _easy_open()], **base)


def _worked_example() -> SwimReport:
    """A fully written-out swim — every count and distance a number, no breaks."""
    from tests.traen.test_swim_report import worked_example

    return worked_example()


def _speed_ratio(distance_m: float, seconds: float) -> float:
    return (distance_m / seconds) / CSS_SPEED


# ── the shape WP13 exists for ────────────────────────────────────────────────


def test_a_vague_swim_meets_both_stated_totals():
    filled = fill_report(_vague())
    assert filled.distance_m == 1800
    gate = run_gate(filled)
    assert gate.swum_seconds == pytest.approx(3600, abs=1)
    assert gate.dead_time_seconds == 0
    assert gate.clean, [f"{f.code}:{f.severity}" for f in gate.flags]


def test_the_sprints_stay_sprints_and_are_scored_per_rep():
    """The point of the work package: 25 m max efforts are recorded as sixteen
    18 s reps at 1.67 x CSS speed, not as one steady swim of the same metres."""
    filled = fill_report(_vague())
    sprints, easy = filled.sets
    assert (sprints.reps, sprints.rep_distance_m, sprints.rep_seconds) == (16, 25, 18)
    resolved = {rs.order: rs for rs in resolve_report(filled)}
    assert len(resolved[1].reps) == 16
    assert {round(_speed_ratio(r.distance_m, r.duration_s), 2) for r in resolved[1].reps} == {1.67}

    per_rep = pace_weighted_measure(filled, [resolved[1]])
    # The same 400 m read as one steady rep swum in the sprint set's whole block.
    steady = _report(
        [SwimSet(order=1, label="400 steady", intent="work", reps=1, rep_distance_m=400,
                 rep_seconds=resolved[1].block_seconds)],
    )
    assert per_rep > 3 * pace_weighted_measure(steady, resolve_report(steady))


def test_every_filled_number_is_marked_and_nothing_else_is():
    filled = fill_report(_vague())
    sprints, easy = filled.sets
    assert sorted(sprints.estimated) == ["break_after_seconds", "reps", "rest_seconds"]
    assert sorted(easy.estimated) == ["rep_distance_m", "rep_seconds"]
    assert filled.fill_version == FILL_VERSION
    # The athlete's numbers are not claimed.
    assert sprints.is_stated("rep_seconds") and not sprints.is_estimated("rep_seconds")


def test_the_worked_numbers_of_the_vague_shape():
    """Pinned, so a change to any rule shows up as a number that moved."""
    filled = fill_report(_vague())
    sprints, easy = filled.sets
    assert sprints.rest_seconds == 36  # twice the 18 s swim: a max effort with no stated rest
    assert easy.rep_distance_m == 1400  # the 1800 m left after 16 x 25, in whole 25 m lengths
    assert easy.rep_seconds == 2519  # easy against CSS: 1400 m at 0.667 x CSS speed
    assert sprints.break_after_seconds == 253  # the time left in the hour, as a break between the sets
    assert pace_weighted_measure(filled, resolve_report(filled)) == pytest.approx(58.4, abs=0.2)


# ── counts ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("word", "count"), [("few", 4), ("some", 8), ("many", 16)])
def test_a_count_left_to_a_word_comes_from_one_table(word, count):
    assert COUNT_FOR_WORD[word] == count
    filled = fill_report(_report([_sprints(count_word=word)]))
    assert filled.sets[0].reps == count
    assert filled.sets[0].is_estimated("reps")


def test_a_lone_word_count_takes_what_the_stated_distance_leaves():
    """The total is the athlete's number and outranks the table: a lot of 100s
    in 2000 m is twenty of them."""
    hundreds = SwimSet(
        order=1, label="a lot of 100s steady", intent="work", reps=1, count_word="many",
        rep_distance_m=100, intensity=["moderate"], intensity_scope="set",
        stated=["rep_distance_m", "intensity"],
    )
    filled = fill_report(_report([hundreds], total_distance_m=2000))
    assert filled.sets[0].reps == 20
    assert filled.distance_m == 2000


def test_with_no_open_distance_the_easiest_word_count_takes_the_remainder():
    hard = SwimSet(
        order=1, label="some hard 50s", intent="work", reps=1, count_word="some",
        rep_distance_m=50, intensity=["hard"], intensity_scope="set",
        stated=["rep_distance_m", "intensity"],
    )
    easy = SwimSet(
        order=2, label="lots of easy 100s", intent="recovery", reps=1, count_word="many",
        rep_distance_m=100, intensity=["easy"], intensity_scope="set",
        stated=["rep_distance_m", "intensity"],
    )
    filled = fill_report(_report([hard, easy], total_distance_m=1500))
    assert [s.reps for s in filled.sets] == [8, 11]
    assert filled.distance_m == 1500


def test_a_stated_count_is_never_replaced_by_a_word():
    """A number beside a word is the athlete's count; the word is noise."""
    stated = _sprints(reps=6)
    filled = fill_report(_report([stated, _easy_open()], total_distance_m=1000))
    assert filled.sets[0].reps == 6
    assert not filled.sets[0].is_estimated("reps")


# ── distances ────────────────────────────────────────────────────────────────


def test_open_parts_share_the_remaining_metres_by_the_same_table_in_whole_lengths():
    warmup = SwimSet(order=1, label="warm up", intent="warmup")
    easy = _easy_open(order=3, count_word="many", label="a lot of easy swimming")
    filled = fill_report(_report([warmup, _sprints(order=2), easy], total_distance_m=2000))
    distances = [s.rep_distance_m for s in filled.sets]
    assert distances == [525, 25, 1075]  # 1600 m left, shared 8:16 (no word counts as some)
    assert all(d % 25 == 0 for d in distances)
    assert filled.distance_m == 2000


def test_a_length_each_never_carries_the_parts_past_the_stated_total():
    """Version 2 floored every rep at one length and never took one back: a vague main set
    (many, one rep) beside eight sprints of a few lengths share 10 lengths 16:32, so the
    sprints took 8 and the main set its floor of 3, and the report stated 275 m of a 250 m
    swim. The main set gives the length back."""
    lots = SwimSet(order=1, label="lots of easy swimming", intent="work", reps=1, count_word="many")
    sprints = SwimSet(order=2, label="8 sprints of a few lengths", intent="work", reps=8, count_word="few")
    filled = fill_report(_report([lots, sprints], total_distance_m=250, css_seconds_per_100m=None))
    assert [(s.reps, s.rep_distance_m) for s in filled.sets] == [(1, 50), (8, 25)]
    assert filled.distance_m == 250


def test_no_fill_on_the_grid_passes_the_stated_total_and_none_moves_where_version_2_fit():
    """The science post review's property grid (E-S151): two open parts of 1, 2, 4, 8 or 12 reps,
    every count word (and none), 25 and 50 m pools, every total of whole lengths from a length a
    rep up to 40 more. No fill passes the stated total, and wherever version 2 (the fill without
    the give-back) did not overrun, version 3 gives its sets exactly."""
    import itertools

    from traen.analytics import swim_fill

    parts = list(itertools.product((1, 2, 4, 8, 12), ("few", "some", "many", None)))
    overran = 0
    for first, second in itertools.product(parts, repeat=2):
        for pool in (25, 50):
            for lengths in range(first[0] + second[0], first[0] + second[0] + 41):
                report = _report(
                    [SwimSet(order=i + 1, label=f"part {i + 1}", intent="work", reps=reps, count_word=word)
                     for i, (reps, word) in enumerate((first, second))],
                    total_distance_m=lengths * pool, pool_length_m=pool, css_seconds_per_100m=None,
                )
                filled = fill_report(report)
                assert filled.distance_m <= lengths * pool, (first, second, pool, lengths)
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(swim_fill, "_give_back", lambda per_rep, reps, order, spare: spare)
                    version_2 = fill_report(report)
                if version_2.distance_m > lengths * pool:
                    overran += 1
                else:
                    assert filled.sets == version_2.sets, (first, second, pool, lengths)
    assert overran  # the grid reaches the shapes version 2 overran


def test_open_parts_share_metres_in_the_planned_pool_length():
    """F10 (science pre-review R2 item 4): when the parse has no pool length, the open parts share
    metres in the planned session's (``general_info.pool_length``): 1600 m left is 32 lengths of
    50 m, shared 8:16, where 25 m lengths read 64. The plan's length reaches the fill only: the
    report's own pool length stays unstated. A stated pool length outranks the plan."""
    warmup = SwimSet(order=1, label="warm up", intent="warmup")
    easy = _easy_open(order=3, count_word="many", label="a lot of easy swimming")
    report = _report([warmup, _sprints(order=2), easy], total_distance_m=2000, pool_length_m=None)

    in_50 = fill_report(report, planned_pool_m=50)
    assert [s.rep_distance_m for s in in_50.sets] == [550, 25, 1050]
    assert in_50.distance_m == 2000 and in_50.pool_length_m is None
    assert [s.rep_distance_m for s in fill_report(report).sets] == [525, 25, 1075]

    stated_25 = report.model_copy(update={"pool_length_m": 25})
    assert [s.rep_distance_m for s in fill_report(stated_25, planned_pool_m=50).sets] == [525, 25, 1075]


def test_a_planned_pool_never_moves_the_stated_total():
    """Science post-review, Must 3: the plan's pool is used only when the metres left are whole
    lengths of it. 2025 m stated leaves 1625 m, not whole 50 m lengths: in 50 m lengths the fill
    gave 2050 m and the gate asked about the athlete's own total; in 25 m lengths it meets it."""
    warmup = SwimSet(order=1, label="warm up", intent="warmup")
    easy = _easy_open(order=3, count_word="many", label="a lot of easy swimming")
    report = _report([warmup, _sprints(order=2), easy], total_distance_m=2025, pool_length_m=None)
    filled = fill_report(report, planned_pool_m=50)
    assert filled.distance_m == 2025
    assert "TOTAL_DISTANCE_UNMET" not in {f.code for f in run_gate(filled).asks}


def test_only_a_planned_25_or_50_m_pool_sets_the_lengths():
    """"25m" is 25 and "50m" is 50; a 25-yard pool and open water keep the 25 m default."""
    assert [planned_pool_m(p) for p in ("25m", "50m", "25y", "open_water", None)] == [25, 50, None, None, None]


def test_metres_that_are_not_whole_lengths_are_asked_about():
    filled = fill_report(_report([_sprints(), _easy_open()], total_distance_m=2010))
    assert filled.distance_m == 2000  # the nearest whole lengths
    asks = {f.code for f in run_gate(filled).asks}
    assert "TOTAL_DISTANCE_UNMET" in asks


def test_word_counts_that_overrun_the_stated_distance_leave_the_open_part_open_and_ask():
    hundreds = SwimSet(
        order=1, label="a lot of 100s", intent="work", reps=1, count_word="many",
        rep_distance_m=100, stated=["rep_distance_m"],
    )
    filled = fill_report(_report([hundreds, _easy_open()], total_distance_m=1500))
    assert filled.sets[1].rep_distance_m is None
    assert "TOTAL_DISTANCE_UNMET" in {f.code for f in run_gate(filled).asks}


def test_an_open_part_without_a_stated_distance_stays_open():
    filled = fill_report(_report([_sprints(), _easy_open()], total_minutes=40))
    assert filled.sets[1].rep_distance_m is None
    assert filled.sets[0].reps == 16


def test_a_timed_part_without_a_distance_is_a_pause_not_metres():
    """A "pause 3 min" line has a time and no distance; it is not swimming."""
    pause = SwimSet(order=2, label="pause 3 min", intent="recovery", rep_seconds=180, stated=["rep_seconds"])
    filled = fill_report(_report([_sprints(), pause, _easy_open(order=3)], total_distance_m=1800))
    assert filled.sets[1].rep_distance_m is None
    assert filled.sets[2].rep_distance_m == 1400


# ── times ────────────────────────────────────────────────────────────────────


def test_a_short_session_speeds_the_easy_parts_up_inside_their_zone():
    filled = fill_report(_vague(total_minutes=50))
    easy = filled.sets[1]
    assert easy.rep_seconds == 2172
    assert _speed_ratio(easy.rep_distance_m, easy.rep_seconds) <= EASY_ZONE_TOP
    assert filled.sets[0].break_after_seconds is None  # nothing left for breaks
    gate = run_gate(filled)
    assert gate.swum_seconds == pytest.approx(3000, abs=1)
    assert gate.clean


def test_when_even_the_top_of_the_zone_cannot_fit_the_gate_keeps_its_overrun():
    filled = fill_report(_vague(total_minutes=45))
    easy = filled.sets[1]
    assert _speed_ratio(easy.rep_distance_m, easy.rep_seconds) == pytest.approx(EASY_ZONE_TOP, abs=0.001)
    assert _speed_ratio(easy.rep_distance_m, easy.rep_seconds) <= EASY_ZONE_TOP
    assert "OVERRUNS_ENVELOPE" in {f.code for f in run_gate(filled).blocking}


def test_time_left_with_no_breaks_mentioned_stays_dead_time():
    filled = fill_report(_vague(breaks=False))
    assert filled.sets[1].rep_seconds == 2519  # not slowed down to fill the hour
    assert all(s.break_after_seconds is None for s in filled.sets)
    assert run_gate(filled).dead_time_seconds == 253


def test_breaks_are_rest_between_the_sets_and_carry_rest_load():
    filled = fill_report(_vague())
    without = fill_report(_vague(breaks=False))
    last_sprint = resolve_report(filled)[0].reps[-1]
    assert last_sprint.rest_after_s == 253  # the break follows the set's last rep
    assert resolve_report(without)[0].reps[-1].rest_after_s == 0
    assert filled.sets[-1].break_after_seconds is None  # nothing after the last set
    gained = pace_weighted_measure(filled, resolve_report(filled)) - pace_weighted_measure(
        without, resolve_report(without)
    )
    # Rest load, at the rest ratio the per-rep model already charges (each total is rounded to 0.1).
    assert gained == pytest.approx(253 / 3600 * REST_SPEED_RATIO**SWIM_LOAD_EXPONENT * 100, abs=0.11)
    assert gained > 0


@pytest.mark.parametrize(("minutes", "asks"), [(60, False), (90, True)])
def test_breaks_past_the_large_gap_share_ask_about_a_missed_set(minutes, asks):
    """D36: the fill hands breaks whatever the sets leave (4:13 of an hour here,
    34:13 of an hour and a half), and the gate asks about them past the share it
    asks about dead time at: a set left out would vanish into them."""
    gate = run_gate(fill_report(_vague(total_minutes=minutes)))
    assert gate.dead_time_seconds == 0
    assert ("LARGE_DEAD_TIME" in {f.code for f in gate.asks}) is asks
    assert gate.clean is not asks


def test_breaks_are_shared_between_every_pair_of_sets():
    warmup = SwimSet(order=1, label="400 warm up", intent="warmup", rep_distance_m=400, stated=["rep_distance_m"])
    sets = [warmup, _sprints(order=2), _easy_open(order=3)]
    filled = fill_report(_report(sets, total_distance_m=2200, total_minutes=75, breaks=True))
    breaks = [s.break_after_seconds for s in filled.sets]
    assert breaks[2] is None
    assert breaks[0] is not None and breaks[1] is not None and abs(breaks[0] - breaks[1]) <= 1
    assert run_gate(filled).dead_time_seconds == 0


def test_a_max_effort_with_a_stated_rest_keeps_it():
    rested = _sprints(rest_seconds=30, stated=["rep_distance_m", "rep_seconds", "intensity", "rest_seconds"])
    filled = fill_report(_report([rested, _easy_open()], total_distance_m=1800))
    assert filled.sets[0].rest_seconds == 30
    assert not filled.sets[0].is_estimated("rest_seconds")


def test_a_race_effort_is_no_max_effort_and_takes_no_two_to_one_rest():
    """Race pace is near CSS, a sustained effort, not a max one (E-S145): before, ``race`` sets
    rested twice their swim like sprints."""
    race = _sprints(label="lots of 25s at race pace, roughly 18 sec each", intensity=["race"])
    filled = fill_report(_report([race, _easy_open()], total_distance_m=1800))
    assert filled.sets[0].rest_seconds is None
    assert not filled.sets[0].is_estimated("rest_seconds")
    sprinted = fill_report(_report([_sprints(), _easy_open()], total_distance_m=1800))
    assert sprinted.sets[0].rest_seconds == 36


def test_race_and_hard_word_counts_tie_and_the_later_takes_the_remainder():
    """The two share one effort rank (E-S145), so neither is the easier: the remainder goes to the
    later set of the two, either way round. Before, ``hard`` ranked below ``race`` and always took it."""
    def counted(order: int, label: str) -> SwimSet:
        return SwimSet(order=order, label=f"some {label} 50s", intent="work", reps=1, count_word="some",
                       rep_distance_m=50, intensity=[label], intensity_scope="set",
                       stated=["rep_distance_m", "intensity"])

    for first, second in (("race", "hard"), ("hard", "race")):
        filled = fill_report(_report([counted(1, first), counted(2, second)], total_distance_m=1000))
        assert [s.reps for s in filled.sets] == [8, 12], (first, second)


def test_an_unlabelled_work_set_is_easier_than_a_hard_one_and_takes_the_remainder():
    """An unlabelled set ranks by its intent on the one effort scale (``swim_fill._INTENT_EFFORT``):
    unlabelled work reads ``moderate``, below ``hard``, as it ranked before the scale was made dense.
    Before, work's own 3 tied the dense ``hard`` 3 and the later set took the remainder."""
    def counted(order: int, label: str | None) -> SwimSet:
        return SwimSet(order=order, label=f"some {label or 'plain'} 50s", intent="work", reps=1,
                       count_word="some", rep_distance_m=50, intensity=[label] if label else [],
                       intensity_scope="set" if label else None,
                       stated=["rep_distance_m", "intensity"] if label else ["rep_distance_m"])

    for sets, reps in (((counted(1, None), counted(2, "hard")), [12, 8]),
                       ((counted(1, "hard"), counted(2, None)), [8, 12])):
        filled = fill_report(_report(list(sets), total_distance_m=1000))
        assert [s.reps for s in filled.sets] == reps


def test_a_missing_pace_comes_from_its_effort_word_against_css():
    filled = fill_report(_report([_sprints(), _easy_open(intensity=[], intensity_scope=None, stated=[])],
                                 total_distance_m=1800))
    easy = filled.sets[1]
    # No effort word: the existing inference's steady-aerobic default, 0.72 x CSS speed.
    assert _speed_ratio(easy.rep_distance_m, easy.rep_seconds) == pytest.approx(0.72, abs=0.002)


def test_without_a_css_counts_and_distances_fill_and_times_do_not():
    filled = fill_report(_vague(css_seconds_per_100m=None))
    assert filled.sets[0].reps == 16
    assert filled.sets[1].rep_distance_m == 1400
    assert filled.sets[1].rep_seconds is None
    assert all(s.break_after_seconds is None for s in filled.sets)


# ── the properties, over a grid of vague swims ───────────────────────────────


def _grid() -> list[SwimReport]:
    """Vague swims across the rules: words, open parts, breaks, short and long time."""
    reports = []
    for minutes in (45, 50, 60, 75, None):
        for distance in (1800, 2400, None):
            for breaks in (True, False):
                for word in ("few", "some", "many"):
                    sets = [
                        SwimSet(order=1, label="400 warm up", intent="warmup", rep_distance_m=400,
                                rep_seconds=520, stated=["rep_distance_m"]),
                        _sprints(order=2, count_word=word),
                        SwimSet(order=3, label="some 100s on 2:10", intent="work", reps=1, count_word="some",
                                rep_distance_m=100, send_off_seconds=130, intensity=["moderate"],
                                intensity_scope="set", stated=["rep_distance_m", "send_off_seconds", "intensity"]),
                        _easy_open(order=4),
                    ]
                    reports.append(_report(sets, total_minutes=minutes, total_distance_m=distance, breaks=breaks))
    return reports


GRID = _grid()


def _failures(check) -> list[tuple[str, str]]:
    """``check`` run on every swim of the grid: each one it fails on, by its totals, and why."""
    failed = []
    for report in GRID:
        try:
            check(report)
        except AssertionError as exc:
            minutes, metres, word = report.total_minutes, report.total_distance_m, report.sets[1].count_word
            failed.append((f"{minutes} min, {metres} m, breaks {report.breaks}, {word}", str(exc)))
    return failed


def _the_stated_numbers_never_move(report):
    filled = fill_report(report)
    assert (filled.total_minutes, filled.total_distance_m, filled.pool_length_m) == (
        report.total_minutes, report.total_distance_m, report.pool_length_m,
    )
    for before, after in zip(report.sets, filled.sets, strict=True):
        for field in before.stated:
            assert getattr(after, field) == getattr(before, field), field
        assert (after.rounds, after.send_off_seconds, after.label, after.intent) == (
            before.rounds, before.send_off_seconds, before.label, before.intent,
        )
        if before.count_word is None:
            assert after.reps == before.reps


def test_the_stated_numbers_never_move():
    assert _failures(_the_stated_numbers_never_move) == []


def _what_changed_is_exactly_what_is_marked(report):
    filled = fill_report(report)
    for before, after in zip(report.sets, filled.sets, strict=True):
        changed = {f for f in FILLABLE if getattr(after, f) != getattr(before, f)}
        assert changed == set(after.estimated)
    assert (filled.fill_version is not None) == any(s.estimated for s in filled.sets)


def test_what_changed_is_exactly_what_is_marked():
    assert _failures(_what_changed_is_exactly_what_is_marked) == []


def _the_totals_are_met_wherever_the_rules_can_meet_them(report):
    filled = fill_report(report)
    gate = run_gate(filled)
    if report.total_distance_m is not None:
        assert filled.distance_m == report.total_distance_m or "TOTAL_DISTANCE_UNMET" in {f.code for f in gate.asks}
    if report.total_minutes is not None:
        envelope = report.total_minutes * 60
        overrun = gate.swum_seconds > envelope + 60
        assert overrun == ("OVERRUNS_ENVELOPE" in {f.code for f in gate.blocking})
        if report.breaks and not overrun and filled.distance_m == report.total_distance_m:
            assert gate.dead_time_seconds <= 1


def test_the_totals_are_met_wherever_the_rules_can_meet_them():
    assert _failures(_the_totals_are_met_wherever_the_rules_can_meet_them) == []


def _every_filled_pace_sits_inside_its_band(report):
    filled = fill_report(report)
    low, high = INFERRED_SPEED_BAND
    for s in filled.sets:
        if not s.is_estimated("rep_seconds"):
            continue
        ratio = _speed_ratio(s.rep_distance_m, s.rep_seconds)
        assert low <= ratio <= high
        if s.intensity == ["easy"]:
            assert ratio <= EASY_ZONE_TOP
    assert "PACE_IMPLAUSIBLE" not in {f.code for f in run_gate(filled).flags}


def test_every_filled_pace_sits_inside_its_band():
    assert _failures(_every_filled_pace_sits_inside_its_band) == []


def _the_same_input_always_gives_the_same_sets(report):
    once = fill_report(report).model_dump(mode="json")
    assert fill_report(report).model_dump(mode="json") == once
    refilled = fill_report(SwimReport.model_validate(once))
    assert refilled.model_dump(mode="json") == once  # filling a filled report changes nothing
    parse = unfill_report(SwimReport.model_validate(once))
    assert parse.model_dump(mode="json") == report.model_dump(mode="json")  # the parse is recoverable
    assert fill_report(parse).model_dump(mode="json") == once


def test_the_same_input_always_gives_the_same_sets():
    assert _failures(_the_same_input_always_gives_the_same_sets) == []


# ── a written-out swim is never touched ──────────────────────────────────────


def test_a_written_out_swim_is_returned_as_it_came():
    report = _worked_example()
    assert not needs_fill(report)
    filled = fill_report(report)
    assert filled.model_dump(mode="json") == report.model_dump(mode="json")
    assert filled.fill_version is None
    assert all(s.estimated == [] for s in filled.sets)


def test_a_written_out_max_effort_keeps_its_unstated_rest_at_zero():
    """The max-effort rest is a fill rule; it never reaches a written-out swim."""
    sprint = SwimSet(
        order=1, label="6x50 all out @0:40", intent="work", reps=6, rep_distance_m=50,
        rep_seconds=40, intensity=["sprint"], intensity_scope="set",
        stated=["rep_distance_m", "rep_seconds", "intensity"],
    )
    report = _report([sprint], total_minutes=20)
    assert fill_report(report).model_dump(mode="json") == report.model_dump(mode="json")


@pytest.mark.parametrize(
    ("report", "vague"),
    [
        (_report([_sprints()]), True),  # a count left to a word
        (_report([_sprints(count_word=None, reps=6), _easy_open()], total_distance_m=1000), True),
        (_report([_sprints(count_word=None, reps=6)], breaks=True), True),
        (_report([_sprints(count_word=None, reps=6), _easy_open()]), False),  # nothing to fill it from
    ],
    ids=["count-word", "open-distance-with-total", "breaks", "open-distance-without-total"],
)
def test_what_makes_a_swim_vague(report, vague):
    assert needs_fill(report) is vague


def test_a_number_cannot_be_both_stated_and_estimated():
    with pytest.raises(ValueError):
        _sprints(estimated=["rep_seconds"])


def test_a_filled_rep_never_outlasts_its_stated_send_off():
    """A rep cannot take longer than the clock it leaves on: a moderate 100 at
    CSS 2:00 would take 2:21, but the athlete made a 2:10 interval."""
    hundreds = SwimSet(
        order=1, label="some 100s on 2:10", intent="work", reps=1, count_word="some",
        rep_distance_m=100, send_off_seconds=130, intensity=["moderate"], intensity_scope="set",
        stated=["rep_distance_m", "send_off_seconds", "intensity"],
    )
    filled = fill_report(_report([hundreds]))
    assert filled.sets[0].rep_seconds == 130
    assert "SEND_OFF_BELOW_WORK" not in {f.code for f in run_gate(filled).flags}


def test_a_filled_report_replays_through_the_transform_as_it_was_frozen():
    """The fill's result is frozen in the report, so a retransform rebuilds the
    laps from it with neither the model nor the fill. The load reads the clock alone."""
    from traen.transformers.manual import ManualTransformer

    filled = fill_report(_vague())
    payload = {
        "sport": "swim", "title": "Pool", "date": "2026-07-28", "duration_minutes": 60,
        "source": "chat", "swim_report": filled.model_dump(mode="json"),
    }
    first = ManualTransformer().transform(payload)
    again = ManualTransformer().transform(payload)
    assert first.load_score == again.load_score == swim_load(60 * 60.0)
    assert first.distance_km == 1.8
    rests = [s.duration_seconds for s in first.splits if s.split_type == "recovery" and s.distance_meters is None]
    assert rests == [36] * 15 + [253]  # the sprints' rests, then the break after their set


def test_a_filled_sprint_is_held_to_the_widest_plausible_band():
    """The fill never prices a rep past what the load model honours."""
    filled = fill_report(_vague())
    for rep in resolve_report(filled)[0].reps:
        assert _speed_ratio(rep.distance_m, rep.duration_s) <= MAX_PLAUSIBLE_SPEED_RATIO
