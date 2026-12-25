"""The Strength card of Stats: the one rep max of each lift that has one, each row its page on the Strength screen."""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.strength_history import ExerciseHistory
from traen.pages.dashboard._card import chip_view
from traen.pages.dashboard._text import day_label
from traen.pages.strength import histories_of
from traen.schemas.dashboard import BestRow, BestsPlot, CardOption, ViewPayload

#: The most lifts a chip lists, the latest done: with the row to every exercise, what a phone's card holds.
_SHOWN = 7
_PARTS = [("lower", "Lower body"), ("upper", "Upper body")]


def build_strength_view(session: Session, *, as_of: dt.date) -> ViewPayload:
    histories = histories_of(session, as_of=as_of)
    options = []
    for part, _ in _PARTS:
        lifts = [history for history in histories
                 if history.kind.body_part == part and history.estimate(as_of) is not None][:_SHOWN]
        if lifts:
            options.append(_option(part, lifts, exercises=len(histories), as_of=as_of))
    return chip_view(options, [("part", "Body part", _PARTS)], empty="No lift with a rep max yet.")


def _option(part: str, lifts: list[ExerciseHistory], *, exercises: int, as_of: dt.date) -> CardOption:
    lead = lifts[0]
    now, tested = lead.estimate(as_of), lead.tested
    said = f"{lead.title} 3 rep max about {now.three:.0f} {lead.unit}"
    if tested is not None:
        said += f", tested at {tested.load:g} {lead.unit} on {day_label(tested.day)} {tested.day.year}"
    return CardOption(
        key=part, chips={"part": part}, value=f"{now.one:.0f}", unit=lead.unit,
        caption=f"{lead.title}, estimated 1 rep max", takeaway=f"{said}.",
        plot=BestsPlot(exercises=exercises, rows=[
            BestRow(metric=lift.title, value=f"{lift.estimate(as_of).one:.0f} {lift.unit}",
                    date=lift.days[-1].log.day, exercise=lift.key) for lift in lifts]),
    )
