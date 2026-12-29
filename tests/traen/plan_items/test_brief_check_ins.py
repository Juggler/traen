"""The brief's check-in lines (recovery-and-readiness items 4a and 4b, 2026-12-10).

**4a.** Part 4 holds one line per active check-in: its answers of the last seven days, each dated, a
0-10 score and yes/no as stored and any other answer as ``text``, a day with no answer left out and no
answer summed or averaged with another (E-S26, Saw 2016), then the prompt, the line clipped. The
fallback cuts them to one line only when the brief passes its budget with them whole even with the
goals and the phase left out.

**4b.** A check-in is "no answer today" only on a day Today asks it (``store.due_check_ins``, the
schedule's rule): on 2026-12-10 the brief listed a long-run foot-pain question as unanswered on a rest
day. Made-up prompts and answers only.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from traen.analytics import plan_measures as pm
from traen.coach.items import brief as brief_module
from traen.coach.items.brief import CHECK_INS_CUT, LEFT_OUT, LEFT_OUT_KEPT_AIMS, LINE_MAX, build_brief
from traen.db.interactions_models import Answer
from traen.db.session import session_scope
from traen.interactions.schedule import describe
from traen.interactions.store import (
    answer_figure,
    create_check_in,
    create_question,
    due_check_ins,
    record_check_in_answer,
)

#: Thursday of 2026-W50, a rest day; the long run is planned on Sunday.
TODAY = dt.date(2026, 12, 10)
LONG_RUN_DAY = dt.date(2026, 12, 13)


def _part(lines: list[str]):
    """A stand-in for the dose and the weeks back and ahead: one line, so a brief here reads the
    check-ins and little else."""
    return lambda session, *, today: lines


def _brief(engine, today: dt.date = TODAY, *, max_chars: int = 24_000):
    with session_scope(engine) as s:
        return build_brief(s, max_chars=max_chars, today=today, measure_reader=pm.print_measure,
                           dose_reader=_part(["made-up dose"]), block_reader=_part(["made-up weeks"]),
                           key_reader=_part(["made-up sessions"]))


def _due(text: str) -> str:
    return text.split("== due and waiting ==\n", 1)[1].split("\n\n== ", 1)[0]


def _line(text: str, question_id: str) -> str:
    (line,) = [line for line in _due(text).splitlines() if question_id in line]
    return line


def _long_run(engine) -> None:
    seed_week(week_yaml("2026-W50", [
        endurance_session(sport="run", day="sun", minutes=95, workout_type="long", sid="s_brieflong1"),
    ]))


def _check_in(engine, prompt: str, kind: str = "scale_0_10", *, active_from: str = "2026-12-01",
              active_to: str = "2026-12-31", on_session: tuple[str, str | None] | None = None) -> str:
    with session_scope(engine) as s:
        question, _ = create_check_in(s, prompt=prompt, kind=kind, active_from=active_from, active_to=active_to,
                                      why=None, source="mcp", today=TODAY, on_session=on_session)
        return question.id


# ── 4b: the unanswered line reads the schedule ───────────────────────────────


def test_a_session_check_in_has_no_answer_today_only_on_a_day_today_asks_it(engine):
    _long_run(engine)
    question = _check_in(engine, "Made-up foot pain on the long run, 0-10?", on_session=("run", "long"))
    with session_scope(engine) as s:
        assert due_check_ins(s, TODAY) == []  # Today does not ask it on the rest day
        assert [q.id for q, answer in due_check_ins(s, LONG_RUN_DAY)] == [question]
    assert _line(_brief(engine).text, question) == (
        f"{question} check-in on run/long days · last 7 days: none · Made-up foot pain on the long run, 0-10?")
    assert _line(_brief(engine, LONG_RUN_DAY).text, question) == (
        f"{question} check-in on run/long days · no answer today · last 7 days: none · Made-up foot pain on the "
        "long run, 0-10?")


def test_an_older_one_off_today_never_asks_says_so_and_a_week_of_none_is_not_read_as_skipped(engine):
    """An older one-off (``once``, the retired in-app agents') whose window holds today is active but asked on no
    day: its line says so in the schedule's own words (``describe``), so its week of "none" does not read as a
    daily check-in skipped (the code review's nit 6, 2026-12-10)."""
    with session_scope(engine) as s:
        once = create_question(s, "Made-up how was the trip?", "text", "2026-12-01", "2026-12-31", "once",
                               source="agent")
        once_id = once.id
        assert due_check_ins(s, TODAY) == [] and describe(once).endswith("not on Today")
    daily = _check_in(engine, "Made-up sleep 0-10?")
    lines = _due(_brief(engine).text).splitlines()
    assert lines == [f"{once_id} check-in not on Today · last 7 days: none · Made-up how was the trip?",
                     f"{daily} check-in · no answer today · last 7 days: none · Made-up sleep 0-10?"]


# ── 4a: the answers ──────────────────────────────────────────────────────────


def _answer(engine, question: str, back: int, value: str) -> None:
    with session_scope(engine) as s:
        record_check_in_answer(s, question, value, (TODAY - dt.timedelta(days=back)).isoformat(), source="mcp",
                               today=TODAY)


#: A text answer's made-up words: never printed.
WORDS = "made-up words Quokka-7731 the athlete never wrote"


def test_each_answer_is_dated_a_score_and_yes_no_as_stored_and_a_text_answer_as_text(engine):
    score, yes_no, words = (_check_in(engine, "Made-up knee 0-10?"), _check_in(engine, "Made-up tired?", "bool"),
                            _check_in(engine, "Made-up how did it feel?", "text"))
    _answer(engine, score, 3, "3")
    _answer(engine, score, 1, "4")  # 12-08 left out: no answer that day, nothing in its place
    _answer(engine, yes_no, 1, "yes")
    _answer(engine, yes_no, 0, "no")
    _answer(engine, words, 2, WORDS)
    text = _brief(engine).text
    assert _due(text).splitlines() == [
        f"{score} check-in · no answer today · last 7 days: 12-07 3, 12-09 4 · Made-up knee 0-10?",
        f"{yes_no} check-in · last 7 days: 12-09 yes, 12-10 no · Made-up tired?",
        f"{words} check-in · no answer today · last 7 days: 12-08 text · Made-up how did it feel?",
    ]
    assert "Quokka" not in text


def test_two_check_ins_keep_their_answers_apart_and_nothing_is_summed_or_averaged(engine):
    knee, calf = _check_in(engine, "Made-up knee 0-10?"), _check_in(engine, "Made-up calf 0-10?")
    for back, (a, b) in enumerate(((2, 6), (5, 9), (3, 1))):
        _answer(engine, knee, back, str(a))
        _answer(engine, calf, back, str(b))
    lines = _due(_brief(engine).text).splitlines()
    assert lines == [
        f"{knee} check-in · last 7 days: 12-08 3, 12-09 5, 12-10 2 · Made-up knee 0-10?",
        f"{calf} check-in · last 7 days: 12-08 1, 12-09 9, 12-10 6 · Made-up calf 0-10?",
    ]


def test_the_window_is_today_and_the_six_days_before(engine):
    question = _check_in(engine, "Made-up sleep 0-10?")
    _answer(engine, question, 7, "1")  # 12-03: the eighth day back
    _answer(engine, question, 6, "2")  # 12-04: the seventh
    assert "last 7 days: 12-04 2 · " in _line(_brief(engine).text, question)


def test_a_check_in_with_no_answer_in_the_seven_days_says_none(engine):
    question = _check_in(engine, "Made-up sleep 0-10?")
    _answer(engine, question, 8, "5")
    assert _line(_brief(engine).text, question) == (
        f"{question} check-in · no answer today · last 7 days: none · Made-up sleep 0-10?")


def test_a_long_prompt_is_clipped_to_the_line_and_the_answers_stay_whole(engine):
    question = _check_in(engine, "Made-up " + "long prompt words " * 20 + "?")
    for back in range(7):
        _answer(engine, question, back, str(back + 3))
    line = _line(_brief(engine).text, question)
    assert len(line) == LINE_MAX and line.endswith("…")
    assert ("· last 7 days: 12-04 9, 12-05 8, 12-06 7, 12-07 6, 12-08 5, 12-09 4, 12-10 3 · Made-up long prompt"
            in line)


def test_no_line_is_printed_when_no_check_in_is_active(engine):
    ended = _check_in(engine, "Made-up ended 0-10?", active_from="2026-11-20", active_to="2026-12-09")
    pending = _check_in(engine, "Made-up pending 0-10?", active_from="2026-12-11")
    _answer(engine, ended, 1, "4")
    text = _brief(engine).text
    assert _due(text) == "none"
    assert ended not in text and pending not in text


@pytest.mark.parametrize(("kind", "value", "shown"), [
    ("scale_0_10", "0", "0"), ("scale_0_10", "10", "10"), ("scale_0_10", "11", None), ("scale_0_10", "٣", None),
    ("bool", "yes", "yes"), ("bool", "no", "no"), ("bool", "Yes", None), ("text", "7", None), ("text", "yes", None),
])
def test_only_a_score_or_yes_no_in_its_stored_form_is_a_figure(kind, value, shown):
    assert answer_figure(kind, value) == shown


def test_an_older_value_outside_its_kind_s_form_prints_as_text(engine):
    question = _check_in(engine, "Made-up tired?", "bool")
    with session_scope(engine) as s:  # no writer stores it now: an older row
        s.add(Answer(question_id=question, answer_date="2026-12-09", value=WORDS, source="athlete",
                     created_at="2026-12-09T08:00:00+00:00"))
    line = _line(_brief(engine).text, question)
    assert "last 7 days: 12-09 text · " in line and "Quokka" not in line


# ── the cut ──────────────────────────────────────────────────────────────────


def _crowded(engine) -> list[str]:
    """A phase with a long method, three goals, ten long notes for the index and three check-ins, one
    unanswered today: what a tightening budget cuts down."""
    with session_scope(engine) as s:
        seed_item(s, "i_cutphase0001", {**MINIMAL["phase"], "starts_on": "2026-12-07", "ends_on": "2027-01-03",
                                         "method": {"run": "made up method words " * 60}})
        for n in range(3):
            seed_item(s, f"i_cutgoal{n:05d}", {**MINIMAL["goal"], "on": "2027-02-07", "title": f"Goal {n} " * 12})
        for n in range(10):
            seed_item(s, f"i_cutnote{n:05d}", {**MINIMAL["note"], "title": f"Note {n} " + "made up " * 12})
    ids = [_check_in(engine, f"Made-up {name} " + "prompt words " * 12) for name in ("knee", "calf", "sleep")]
    for question in ids[1:]:
        for back in range(7):
            _answer(engine, question, back, str(back))
    return ids


def _state(brief) -> tuple[bool, bool]:
    """Whether the check-ins print whole, and whether the goals and the phase do (whole or cut down)."""
    about = brief.text.split("\n\n")[0]
    return CHECK_INS_CUT not in brief.cut, LEFT_OUT not in about or LEFT_OUT_KEPT_AIMS in about


def test_the_fallback_keeps_the_check_ins_whole_before_the_goals_and_phase_and_cuts_them_last(engine, monkeypatch):
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    knee, *_ = _crowded(engine)
    order = [(True, True), (True, False), (False, True), (False, False)]
    seen, size = [], 24_000
    while True:
        brief = _brief(engine, max_chars=size)
        seen.append(_state(brief))
        if not _state(brief)[0]:
            (line,) = [line for line in _due(brief.text).splitlines() if "check-in" in line]
            assert line == f"3 check-ins cut to fit; no answer today: {knee}"
            assert brief.cut[-1] == CHECK_INS_CUT and "the rest to the index counts" in brief.cut
        if brief.over_budget:
            break
        size = min(size, brief.chars) - 1
    # As the budget tightens the states only move down the order: the check-ins whole outlast the goals
    # and the phase, and are cut only when nothing fits with them whole.
    ranks = [order.index(state) for state in seen]
    assert ranks == sorted(ranks)
    assert (True, False) in seen and (False, False) in seen


def test_with_the_never_cut_part_alone_over_the_check_ins_are_cut_to_one_line(engine, monkeypatch):
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _crowded(engine)
    brief = _brief(engine, max_chars=200)
    assert brief.over_budget and brief.cut == ["the rest to the index counts", CHECK_INS_CUT]
    assert "over budget: the never-cut part alone is" in brief.text
    assert "3 check-ins cut to fit; no answer today: " in _due(brief.text)
