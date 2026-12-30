"""The second opinion's two published tools: asking for one, and reading and answering it (``traen.opinion``).

Both are writes, so neither the reader itself nor the check of the weekly review is ever given them. Neither awaits a
model: asking stores a row the app's runner works, and reading waits for that row.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import Field

from traen.app.surface import write_author
from traen.app.tools.entry import athlete_scope, scoped_session
from traen.opinion import store
from traen.opinion.store import Asked, OpinionAnswer

#: How long :func:`second_opinion` waits for a reading. A Claude client ends a tool call that takes too long (some near
#: a minute), so at ``/mcp`` it comes back in time and is called again. The chat's own turn waits it out: a second call
#: there would send the whole conversation again.
WAIT_S = {"mcp": 45.0, "coach": 16 * 60.0}
MAX_DRAFT, MAX_WORDS = 12_000, 4_000


# Rationale (unpublished): asked before the write, because a plan already stored is the first thing the reader reads,
# and a judge that has seen the answer moves towards it (science/evidence.md E-S331; arXiv 2607.05904). The draft is
# prose, not the YAML the writes take: a block's shape is weeks, hours and key sessions, and the YAML of its first
# sessions would be written twice. `told` is there because the reader never sees the conversation: a limit the athlete
# just named would come back as a point.
def ask_second_opinion(
    *,
    decision: Annotated[Literal["block", "taper", "return"], Field(
        description="block: also an overload, a camp, or the weeks from one key event to the next.")],
    starts_on: Annotated[dt.date, Field(description="The first day it covers.")],
    ends_on: Annotated[dt.date, Field(description="The last day it covers.")],
    draft: Annotated[str, Field(min_length=1, max_length=MAX_DRAFT, description=(
        "What you mean to write: each week's hours by sport, long, hard and key sessions; no reasons."))],
    reasons: Annotated[str, Field(min_length=1, max_length=MAX_WORDS,
                                  description="Why; shown last, once it has judged the draft.")],
    told: Annotated[str, Field(max_length=MAX_WORDS, description=(
        "What the athlete or a clinician said that bears on it and traen does not hold, in their words."))] = "",
) -> dict:
    """Asks a fresh AI reader, which may be the same model as you, for a second opinion on a training decision before
    you write it: a new block, a taper for an event ranked A, or a return after about a week or more of training lost,
    or changed by illness or injury. It has not seen this conversation. It reads traen and the evidence and writes
    down its own view, then sees your draft, and your reasons last. Ask before put_plan_items and put_sessions: a plan
    already stored is the first thing it reads. It takes some minutes. Returns {id, status}; second_opinion waits for
    it and returns it. At most three in seven days, one at a time."""
    author = write_author()
    asked = Asked(decision=decision, starts_on=starts_on, ends_on=ends_on, draft=draft, told=told, reasons=reasons)
    with athlete_scope() as athlete_id:
        with scoped_session() as s:
            row, new = store.ask(s, caller=author, asked=asked, now=dt.datetime.now(dt.timezone.utc))
            out = {"id": row.id, "status": row.status}
        if new:  # after the commit: the runner reads the row
            store.queued(athlete_id, out["id"])
    return out


def second_opinion(
    id: Annotated[str | None, Field(max_length=40, description="The id it was given. Default: the latest.")] = None,
    answers: Annotated[list[OpinionAnswer] | None, Field(
        max_length=10, description="What you did with its points, once the plan is written.")] = None,
) -> dict:
    """Returns a second opinion, and records what you did with it. While it is still being read the call waits, and may
    come back with status queued or running: call again, or go on and read it later. It holds the reader's own view
    from before it saw your draft, its points, those your reasons settled, what it checked and what it could not. A
    material point is one the reader holds to be a real problem, a choice another sound way to coach (short_of: raised
    as a problem, but missing what one needs); no point is a normal result. The reader can be wrong, and the decision
    is yours: kept, with why, is a full answer. Answer each point; the athlete reads the points and your answers in
    the app."""
    author = write_author()
    with athlete_scope():
        with scoped_session() as s:
            if answers:
                answers = [OpinionAnswer.model_validate(a) for a in answers]
                store.answer(s, id, answers, by=author, now=dt.datetime.now(dt.timezone.utc))
            opinion_id = store.find(s, id).id
        store.wait(opinion_id, WAIT_S.get(author, 0.0))
        with scoped_session() as s:
            return store.view(store.find(s, opinion_id))
