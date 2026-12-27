"""The Strength card of Stats: each exercise's last sets, beside the one rep max of a lift that has one, each row its
page on the Strength screen, and the way to every exercise."""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.strength_history import ExerciseHistory
from traen.pages.dashboard._card import chip_view
from traen.pages.dashboard._text import day_label
from traen.pages.strength import histories_of, sets_label
from traen.schemas.dashboard import BestRow, BestsPlot, CardOption, ViewPayload

#: The most exercises a chip lists, the lifts with a rep max first: with the row to them all, what a phone's card holds.
_SHOWN = 7
#: How long after its last day an exercise without a rep max stays listed.
_LATELY = dt.timedelta(weeks=12)
_NO_MAX = "No lift with a rep max yet."
_PARTS = [("lower", "Lower body"), ("upper", "Upper body")]


def build_strength_view(session: Session, *, as_of: dt.date) -> ViewPayload:
    histories = histories_of(session, as_of=as_of)
    # An exercise without a rep max: on one leg, against bodyweight or a light weight.
    others = [history for history in histories if history.estimate(as_of) is None and history.days
              and as_of - history.days[-1].log.day <= _LATELY]
    options = []
    for part, _ in _PARTS:
        lifts = sorted((history for history in histories
                        if history.kind.body_part == part and history.estimate(as_of) is not None),
                       key=lambda history: history.evidence[-1].day, reverse=True)[:_SHOWN]
        if lifts:
            listed = [*lifts, *(history for history in others if history.kind.body_part == part)][:_SHOWN]
            options.append(_option(part, listed, exercises=len(histories), as_of=as_of))
    if histories and not options:
        options = [CardOption(key="all", chips={"part": "all"}, takeaway=_NO_MAX,
                              plot=_rows(others[:_SHOWN], len(histories), as_of))]
    return chip_view(options, [("part", "Body part", _PARTS)], empty=_NO_MAX)


def _rows(listed: list[ExerciseHistory], exercises: int, as_of: dt.date) -> BestsPlot:
    return BestsPlot(exercises=exercises, rows=[_row(history, as_of) for history in listed])


def _row(history: ExerciseHistory, as_of: dt.date) -> BestRow:
    now = history.estimate(as_of)
    row = BestRow(metric=history.title, value=f"≈ {now.one:.0f} {history.unit}" if now else None,
                  exercise=history.key, date=history.evidence[-1].day if history.evidence else history.days[-1].log.day)
    if not history.days:  # its maxes were all typed in
        return row
    sets = history.days[-1].sets
    loads = [value.done.actual_load for value in sets if value.done.actual_load
             and value.done.load_semantics == "external"]
    heaviest = [value for value in sets if not loads or value.done.actual_load == max(loads)]
    return row.model_copy(update={"date": history.days[-1].log.day, "last": sets_label(heaviest)})


def _option(part: str, listed: list[ExerciseHistory], *, exercises: int, as_of: dt.date) -> CardOption:
    lead = listed[0]
    now, tested = lead.estimate(as_of), lead.tested
    said = f"3 rep max about {now.three:.0f} {lead.unit}"
    if tested is not None:
        said = f"tested at {tested.load:g} {lead.unit} on {day_label(tested.day)} {tested.day.year}; {said}"
    return CardOption(
        key=part, chips={"part": part}, value=f"{now.one:.0f}", unit=lead.unit,
        caption=f"{lead.title}, estimated 1 rep max", takeaway=f"{lead.title} {said}.",
        plot=_rows(listed, exercises, as_of),
    )
