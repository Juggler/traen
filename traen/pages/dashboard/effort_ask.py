"""The one question Today asks after a hard run or ride: how hard its hardest part was (D313).

A recording shows what was held, never whether more was there, and the ability curve learns most from an all-out effort
(``analytics.ability_curve``). So a session is asked about when its best at any size the curve covers came to
:data:`ASK_FROM` of what the curve of its morning said could be held. The heart rate it reached and a race mark on the
recording were tried beside that and caught nothing more.

One question at a time, the latest session's, on Today for :data:`ASK_DAYS` days or until anything is said of the
hardest part, here, on the session's own page or through the athlete's Claude; an answer covers that day's other
recordings of the sport, often the same session twice. Nothing is stored but the answer (``SessionReport``).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.ability_curve import AbilityCurve, Outing
from traen.analytics.ability_outings import SHAPES, ability_curve, outings
from traen.db.models import ActivityResult, RawActivity
from traen.interactions.session_report import reports_by_raw_id
from traen.pages.dashboard.progress import effort_words
from traen.schemas.dashboard import EffortAsk
from traen.timezone import athlete_day, utc_bounds_for_local_days

#: The owner's own (his ask of 12-23): about one ride a month and as many runs, his known all-out efforts among them.
ASK_FROM = 0.9
#: Under a week, so the day's name is enough to say which session it was.
ASK_DAYS = 6


def reached(curve: AbilityCurve, outing: Outing) -> tuple[float, float] | None:
    """The size at which a session came nearest to the curve of its morning, and its share of it."""
    morning = {e.size: e.value for e in curve.on(outing.day, list(outing.bests))}
    return max(((size, outing.bests[size] / could) for size, could in morning.items()), key=lambda at: at[1],
               default=None)


def effort_ask(session: Session, *, as_of: dt.date) -> EffortAsk | None:
    """The session Today asks about, or None."""
    rows = session.execute(
        select(RawActivity.id, RawActivity.provider_activity_id, ActivityResult.sport_type, ActivityResult.started_at)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.sport_type.in_(SHAPES), ActivityResult.started_at.between(
            *utc_bounds_for_local_days(as_of - dt.timedelta(days=ASK_DAYS - 1), as_of)))
        .order_by(ActivityResult.started_at.desc(), ActivityResult.id)
    ).all()
    said = reports_by_raw_id(session, [row.id for row in rows])
    answered = {(row.sport_type, athlete_day(row.started_at)) for row in rows if (r := said.get(row.id))
                and any(answer is not None for answer in (r.effort_label, r.fresh, r.minutes_in_reserve))}
    for row in rows:
        sport, day = row.sport_type, athlete_day(row.started_at)
        if (sport, day) in answered:
            continue
        outing = next(o for o in outings(session, sport) if o.key == row.provider_activity_id)
        best = reached(ability_curve(session, sport), outing)
        if best is not None and best[1] >= ASK_FROM:
            return EffortAsk(activity_key=outing.key, sport=sport.value, date=day,
                             effort=effort_words(sport.value, best[0]), percent=round(100 * best[1]))
    return None
