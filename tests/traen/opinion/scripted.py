"""A reader's scripted answers and a coach's invented question, for the second opinion's tests."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from tests.traen.chat.fakes import Reply, text
from traen.opinion.store import Asked

DRAFT = "DRAFTWORD Weeks 1 to 3: 6 h, long ride 2 h; week 4 easy, 4 h."
REASONS = "REASONWORD The races in spring need the bike first."
TOLD = "TOLDWORD I can only swim on Tuesdays this winter."
VIEW = {"stands": "VIEWWORD Six steady weeks.", "aim": "Build the bike.", "load": "Up on the bike.",
        "key_sessions": "One long ride.", "unknown": ["The pool's hours"]}
NO_VIEW = {"stands": "", "aim": "", "load": "", "key_sessions": "", "unknown": []}
POINT = {"weight": "material", "test": "limit", "about": "POINTWORD Two hard runs in week 2",
         "read": "rule i_made0up (plan_brief)", "stake": "The rule is there for the calf.",
         "smallest_change": "Move one to the bike.", "watch": "WATCHWORD Morning stiffness", "watch_by": "",
         "sport": "", "completed": "", "drafted": "", "direction": "", "theme": "", "grade": ""}
CHOICE = {**POINT, "weight": "choice", "test": "none", "about": "Threshold before VO2max"}


def asked(**over) -> Asked:
    today = dt.date.today()
    return Asked.model_validate({"decision": "block", "starts_on": today + dt.timedelta(days=5),
                                 "ends_on": today + dt.timedelta(days=32), "draft": DRAFT, "told": TOLD,
                                 "reasons": REASONS, **over})


def answer(*, view: dict | None = None, points: tuple[dict, ...] = (), withdrawn: tuple[dict, ...] = (),
           **over: Any) -> Reply:
    return text(json.dumps({"view": view or NO_VIEW, "points": list(points), "withdrawn": list(withdrawn),
                            "checked": [], "not_verified": [], **over}))


def three_steps(*points: dict, withdrawn: tuple[dict, ...] = ()) -> list[Reply]:
    """The reader's three answers: its view, ``points``, and what the reasons settled."""
    return [answer(view=VIEW), answer(points=points, checked=["the load"], not_verified=["the pool's hours"]),
            answer(withdrawn=withdrawn)]
