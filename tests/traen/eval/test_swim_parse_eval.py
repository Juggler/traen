"""The live swim-parse eval's own scorer — what it counts as right, as silent, as failed.

The eval decided which effort the parser ships at (2026-09-25), so its judgement is
pinned here: a scorer nobody scores is an opinion
(b5ff3d60:wiki/overall-project/project-framework/coaching-quality.md §8). No model runs;
every report is built by hand.
"""

from __future__ import annotations

import json

import pytest

from scripts.eval import swim_parse as swim_eval
from traen.schemas.swim_report import ParseFlag, SwimReport, SwimSet
from traen.transformers.swim_report import pace_weighted_measure, resolve_report

TEXT = "400 warm up, 600 technique\n8x100 on 1:40, holding 1:25\n200 down\nTotal 45 min"


def _report(*, work_reps: int = 8, flags: list[ParseFlag] | None = None) -> SwimReport:
    """A clean parse: the work set's numbers are the athlete's, the rest inferred.
    The first line holds two swims, so two sets carry it as their label."""
    return SwimReport.model_validate(dict(
        text=TEXT, total_minutes=45, pool_length_m=25, css_seconds_per_100m=85.0,
        sets=[
            SwimSet(order=1, label="400 warm up, 600 technique", intent="warmup",
                    reps=1, rep_distance_m=400, rep_seconds=480, stated=["rep_distance_m"]),
            SwimSet(order=2, label="400 warm up, 600 technique", intent="technique",
                    reps=1, rep_distance_m=600, rep_seconds=780, stated=["rep_distance_m"]),
            SwimSet(order=3, label="8x100 on 1:40, holding 1:25", intent="work",
                    reps=work_reps, rep_distance_m=100, rep_seconds=85, send_off_seconds=100,
                    stated=["rep_distance_m", "rep_seconds", "send_off_seconds"]),
            SwimSet(order=4, label="200 down", intent="cooldown",
                    reps=1, rep_distance_m=200, rep_seconds=240, stated=["rep_distance_m"]),
        ],
        flags=flags or [],
    ))


def _case(**expected) -> dict:
    return {"name": "c", "text": TEXT, "css_seconds_per_100m": 85.0, "expected": expected}


def test_a_set_keyed_by_the_athletes_words_ignores_spacing_and_case():
    want = {"label": "8X100 ON 1:40", "reps": 8, "rep_distance_m": 100.0, "rep_seconds": 85.0,
            "send_off_seconds": 100.0}
    row = swim_eval.score_case(_case(sets=[want]), _report())
    assert row["work_fidelity"] == 1.0
    assert row["misses"] == []


def test_a_line_holding_two_swims_matches_each_half_by_its_distance():
    """"400 warm up, 600 technique" labels two sets; the labelled distance picks
    the right one, and a set matched once is not matched again."""
    row = swim_eval.score_case(_case(sets=[
        {"label": "600 technique", "rep_distance_m": 600.0},
        {"label": "400 warm up", "rep_distance_m": 400.0},
    ]), _report())
    assert row["work_fidelity"] == 1.0


def test_a_rewritten_label_falls_back_to_the_labelled_shape():
    row = swim_eval.score_case(_case(sets=[{"label": "eight hundreds", "reps": 8, "rep_distance_m": 100.0}]),
                               _report())
    assert row["work_fidelity"] == 1.0


def test_a_wrong_field_is_a_named_miss():
    row = swim_eval.score_case(_case(sets=[{"label": "8x100", "reps": 8, "rep_seconds": 90.0}]), _report())
    assert row["work_fidelity"] == 0.5
    assert row["misses"] == ["8x100.rep_seconds: want 90.0 got 85.0"]


def test_send_off_and_rest_are_scored_as_one_clock():
    """1:40 send-off on an 85 s rep IS 15 s rest; a label in either spelling passes."""
    row = swim_eval.score_case(_case(sets=[{"label": "8x100", "rep_seconds": 85.0, "rest_seconds": 15.0}]),
                               _report())
    assert row["work_fidelity"] == 1.0


def test_total_reps_scores_the_product_where_the_nesting_is_open():
    row = swim_eval.score_case(_case(sets=[{"label": "8x100", "total_reps": 8}]), _report())
    assert row["work_fidelity"] == 1.0
    row = swim_eval.score_case(_case(sets=[{"label": "8x100", "total_reps": 12}]), _report())
    assert row["misses"] == ["8x100.total_reps: want 12 got 8"]


def test_accounted_metres_accept_any_listed_reading():
    assert swim_eval.score_case(_case(total_distance_m=2000), _report())["distance_ok"] is True
    assert swim_eval.score_case(_case(total_distance_m=[1800, 2000]), _report())["distance_ok"] is True
    assert swim_eval.score_case(_case(total_distance_m=2400), _report())["distance_ok"] is False
    assert swim_eval.score_case(_case(), _report())["distance_ok"] is None


def test_wrong_metres_are_silent_only_when_nothing_asked():
    """The metres are the one number a misread nested repeat always moves. Wrong
    and unflagged is the silent error; wrong but asked about is the design working."""
    silent = swim_eval.score_case(_case(total_distance_m=2400), _report())
    assert silent["clean"] is True
    assert silent["silent_error"] is True

    # A unit ambiguity moves distance, so the gate always asks about it.
    asked = swim_eval.score_case(_case(total_distance_m=2400), _report(flags=[ParseFlag(
        code="UNIT_AMBIGUOUS", set_order=3, message="metres or yards",
        options=["WORK 8x100m", "WORK 8x100y"],
    )]))
    assert asked["clean"] is False
    assert asked["silent_error"] is False


def test_a_position_keyed_label_still_scores_by_order():
    row = swim_eval.score_case(_case(sets=[{"order": 3, "reps": 8, "rep_distance_m": 100.0}]), _report())
    assert row["work_fidelity"] == 1.0


def test_the_eval_scores_load_error_on_the_pace_weighted_measure_not_the_flat_load():
    """A swim's load is its clock alone (WORKLOG D146), so scored on it every parse of a timed swim
    would be exact, however wrong its paces, and a swim without a total would breach every range."""
    report = _report()
    measure = pace_weighted_measure(report, resolve_report(report))
    case = _case(estimated_tss=measure, estimated_tss_range=[measure - 1, measure + 1])
    right = swim_eval.score_case(case, report)
    assert (right["tss"], right["load_error"], right["breaches"]) == (measure, 0.0, [])

    easy = report.sets[2].model_copy(update={"rep_seconds": 97})
    wrong = swim_eval.score_case(case, report.model_copy(update={"sets": [*report.sets[:2], easy, report.sets[3]]}))
    assert wrong["load_error"] > 0.1 and wrong["breaches"]

    untimed = report.model_copy(update={"total_minutes": None})
    assert swim_eval.score_case(case, untimed)["breaches"] == []


VAGUE = "Pool, 1800 m in 60 min total. Loads of 25s all out, about 18 sec each, the rest easy, a few breaks."


def _vague_parse() -> SwimReport:
    """A vague case as the parse hands it back: the count a word, the easy part
    open, nothing filled. Synthetic."""
    return SwimReport.model_validate(dict(
        text=VAGUE, total_minutes=60, total_distance_m=1800, breaks=True, css_seconds_per_100m=120.0,
        sets=[
            SwimSet(order=1, label="Loads of 25s all out, about 18 sec each", intent="work", reps=1,
                    count_word="many", rep_distance_m=25, rep_seconds=18, intensity=["sprint"],
                    intensity_scope="set", stated=["rep_distance_m", "rep_seconds", "intensity"]),
            SwimSet(order=2, label="the rest easy", intent="recovery", intensity=["easy"],
                    intensity_scope="set", stated=["intensity"]),
        ],
    ))


def test_a_word_count_is_scored_as_the_word_the_parse_recorded():
    case = _case(sets=[{"label": "25s", "count_word": "many"}])
    assert swim_eval.score_case(case, _vague_parse())["work_fidelity"] == 1.0
    case = _case(sets=[{"label": "25s", "count_word": "some"}])
    assert swim_eval.score_case(case, _vague_parse())["misses"] == ["25s.count_word: want some got many"]


@pytest.mark.anyio
async def test_the_eval_scores_a_vague_case_on_its_filled_sets(tmp_path, monkeypatch):
    """Production fills after the vote, so the eval does too: a vague case is
    scored on the sets the athlete reads back — the count from its word, the open
    part fitted to the stated distance — and a written-out case is untouched."""
    vague = {"name": "vague", "text": VAGUE, "css_seconds_per_100m": 120.0, "expected": {
        "total_distance_m": 1800, "swum_seconds_range": [3540, 3600],
        "sets": [{"label": "25s", "reps": 16, "count_word": "many", "rep_seconds": 18.0}],
    }}
    (tmp_path / "vague.json").write_text(json.dumps(vague), encoding="utf-8")
    (tmp_path / "written.json").write_text(json.dumps(_case(total_distance_m=2000)), encoding="utf-8")

    async def _parse(text, *, subject, css_seconds_per_100m=None, constants=None, samples=None):
        return _vague_parse() if text == VAGUE else _report()

    monkeypatch.setattr(swim_eval, "parse_swim_report", _parse)
    out = tmp_path / "runs.json"
    assert await swim_eval.run(None, "eval@local", False, corpus=tmp_path, out=out) == 0
    rows = {r["name"]: r for r in json.loads(out.read_text(encoding="utf-8"))}
    assert rows["vague"]["work_fidelity"] == 1.0 and rows["vague"]["distance_ok"] is True
    assert rows["vague"]["breaches"] == [] and rows["vague"]["clean"] is True
    assert rows["vague"]["report"]["fill_version"] is not None
    assert rows["written"]["report"]["fill_version"] is None


def _ideal(*sets: dict, **report) -> SwimReport:
    return SwimReport.model_validate({"text": "ideal", **report, "sets": [
        {"order": i, **s} for i, s in enumerate(sets, start=1)
    ]})


#: What a faithful transcription of each vague corpus case is: the words kept as
#: words, nothing invented. Filled and scored, each must meet its own labels, so a
#: miss in the live run is the model's and never a label the fill cannot reach.
IDEAL_VAGUE = {
    "vague-sprints-easy-breaks": _ideal(
        dict(label="Lots of 25m all-out efforts, around 17 seconds each", intent="work", count_word="many",
             rep_distance_m=25, rep_seconds=17, intensity=["sprint"],
             stated=["rep_distance_m", "rep_seconds", "intensity"]),
        dict(label="otherwise easy swimming", intent="recovery", intensity=["easy"], stated=["intensity"]),
        total_minutes=55, total_distance_m=2000, breaks=True, css_seconds_per_100m=115.0,
    ),
    "vague-danish-sprints-breaks": _ideal(
        dict(label="Masser af 25'ere max, ca. 19 sek. hver", intent="work", count_word="many",
             rep_distance_m=25, rep_seconds=19, intensity=["sprint"],
             stated=["rep_distance_m", "rep_seconds", "intensity"]),
        dict(label="resten roligt", intent="recovery", intensity=["easy"], stated=["intensity"]),
        total_minutes=45, total_distance_m=1500, breaks=True, css_seconds_per_100m=105.0,
    ),
    "vague-some-hundreds-open-ends": _ideal(
        dict(label="warm up", intent="warmup"),
        dict(label="some 100s hard on 1:45", intent="work", count_word="some", rep_distance_m=100,
             send_off_seconds=105, intensity=["hard"],
             stated=["rep_distance_m", "send_off_seconds", "intensity"]),
        dict(label="cool down", intent="cooldown"),
        total_minutes=50, total_distance_m=2500, css_seconds_per_100m=90.0,
    ),
    "vague-word-count-pinned-by-distance": _ideal(
        dict(label="a lot of 100s steady", intent="work", count_word="many", rep_distance_m=100,
             intensity=["moderate"], stated=["rep_distance_m", "intensity"]),
        total_distance_m=2000, css_seconds_per_100m=95.0,
    ),
    "vague-few-fifties-time-only": _ideal(
        dict(label="a few 50s fast", intent="work", count_word="few", rep_distance_m=50, intensity=["hard"],
             stated=["rep_distance_m", "intensity"]),
        dict(label="plenty of easy swimming between them", intent="recovery", count_word="many",
             intensity=["easy"], stated=["intensity"]),
        total_minutes=45, css_seconds_per_100m=100.0,
    ),
}


@pytest.mark.parametrize("name", sorted(IDEAL_VAGUE))
def test_each_vague_corpus_case_is_met_by_a_faithful_transcription(name):
    from traen.analytics.swim_fill import fill_report

    (case,) = swim_eval.load_cases([name])
    row = swim_eval.score_case(case, fill_report(IDEAL_VAGUE[name]))
    assert row["work_fidelity"] == 1.0, row["misses"]
    assert row["breaches"] == []
    assert row["distance_ok"] in (True, None)
    assert not row["silent_error"]


@pytest.mark.anyio
async def test_a_parse_that_raises_is_a_counted_failure_and_fails_the_run(tmp_path, monkeypatch, capsys):
    """What the athlete needs is that every send comes back with a report. A raise
    is recorded against its case and repeat, and the exit code says so."""
    (tmp_path / "ok.json").write_text(json.dumps(_case(total_distance_m=2000)), encoding="utf-8")
    (tmp_path / "boom.json").write_text(json.dumps({**_case(), "text": "boom"}), encoding="utf-8")

    async def _parse(text, *, subject, css_seconds_per_100m=None, constants=None, samples=None):
        if text == "boom":
            raise RuntimeError("stopped at the ceiling")
        return _report()

    monkeypatch.setattr(swim_eval, "parse_swim_report", _parse)
    out = tmp_path / "runs.json"

    code = await swim_eval.run(None, "eval@local", False, corpus=tmp_path, repeat=2, concurrency=1, out=out)

    assert code == 1
    rows = json.loads(out.read_text(encoding="utf-8"))
    assert sorted((r["name"], r["repeat"], r["ok"]) for r in rows) == [
        ("boom", 1, False), ("boom", 2, False), ("ok", 1, True), ("ok", 2, True),
    ]
    assert "2 FAILED" in capsys.readouterr().out
