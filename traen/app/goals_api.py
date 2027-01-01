"""The goals REST endpoints: the athlete's own goals on their Profile, added and changed by the athlete.

Under the dashboard's own login (``require_athlete``) and row-level security; Pydantic at every boundary
(``traen.schemas.goal_edits``: the athlete's own fields, never the coach's). The write is
``traen.coach.items.goal_edit``, a plan item's like a coach's, authored :data:`~traen.interactions.input_log.APP`.
Every answer is the goals as the Profile now shows them (:func:`own_edit_answer`). **No route deletes a goal**: it is
dropped, and a dropped goal can be brought back (``PATCH`` with ``dropped``).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends
from sqlalchemy import Engine

from traen.app.own_edit_answer import own_edit_answer
from traen.app.web_auth import require_athlete
from traen.coach.items.goal_edit import add_goal, change_goal, undo_goal_change
from traen.interactions.input_log import APP
from traen.pages.dashboard.goals import build_goals
from traen.schemas.dashboard import ProfileGoals
from traen.schemas.goal_edits import GoalChanges, GoalUndo, NewGoal

router = APIRouter(prefix="/api/goals", tags=["goals"])


def _goals_after(athlete_id: uuid.UUID, write: Callable[[Engine], object]) -> ProfileGoals:
    return own_edit_answer(athlete_id, write, build_goals)


@router.post("", status_code=201, response_model=ProfileGoals)
def add(payload: NewGoal, athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileGoals:
    """Add a goal in the athlete's own words. One that already says the same is not added twice."""
    return _goals_after(athlete_id, lambda engine: add_goal(engine, payload, author=APP))


@router.patch("/{goal_id}", response_model=ProfileGoals)
def change(goal_id: str, payload: GoalChanges, athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileGoals:
    """Change what is the athlete's in a goal, drop it or bring it back. ``revision`` is the goal as the screen showed
    it: refused (``GOAL_CHANGED``) when the athlete's part of it changed since."""
    return _goals_after(athlete_id, lambda engine: change_goal(engine, goal_id, payload, author=APP))


@router.post("/{goal_id}/undo", response_model=ProfileGoals)
def undo(goal_id: str, payload: GoalUndo, athlete_id: uuid.UUID = Depends(require_athlete)) -> ProfileGoals:
    """Take back the last change of what is the athlete's in a goal, whoever made it."""
    return _goals_after(athlete_id, lambda engine: undo_goal_change(engine, goal_id, payload.revision, author=APP))
