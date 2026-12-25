"""What an exercise trains, read from its id and name: its movement, its body part, whether it is a warm-up and
whether a one rep max test fits it (WORKLOG D317).

A closed list of words, first match wins, so nothing is asked of the coach or the athlete and an exercise logged
years ago is placed as well as a new one. An exercise no word places is ``other``. A new exercise that lands in the
wrong place is one word here and one row in the test.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal, NamedTuple

BodyPart = Literal["lower", "upper", "core", "other"]
Movement = Literal["squat", "single_leg", "hinge", "knee", "hip", "calf", "ankle_foot", "push", "pull", "core",
                   "mobility", "other"]

BODY_PART: dict[Movement, BodyPart] = {
    "squat": "lower", "single_leg": "lower", "hinge": "lower", "knee": "lower", "hip": "lower", "calf": "lower",
    "ankle_foot": "lower", "push": "upper", "pull": "upper", "core": "core", "mobility": "other", "other": "other",
}

#: In this order: what an exercise is for before what it looks like ("calf massage", "side plank row"), and the
#: longer name before the word inside it ("leg press" before "press", "split squat" before "squat").
_MOVEMENTS: tuple[tuple[Movement, str], ...] = (
    ("mobility", r"massage|stretch|mobility|glide|slider|opener|foam roll|hip switch|\bcars\b"),
    ("ankle_foot", r"tibialis|\btib\b|dorsiflexion|plantar ?flexion|inversion|eversion|short foot|\barch\b|\btoe\b"
                   r"(?=.*(yoga|curl|raise|spread))"),
    ("calf", r"(heel|calf) raise|\bcalf\b|\bcalves\b"),
    ("knee", r"leg extension|knee extension|leg curl|hamstring curl|nordic"),
    ("hinge", r"deadlift|\brdl\b|romanian|hip thrust|glute bridge|good morning|\bswings?\b|back extension"),
    ("single_leg", r"split squat|bulgarian|lunge|step (up|down)|pistol|(single|one) leg (squat|press)"),
    ("squat", r"squat|leg press"),
    ("hip", r"clam ?shell|abduction|adduction|copenhagen|\bhip\b"),
    ("core", r"plank|dead ?bug|bird ?dog|pallof|crunch|sit ?up|\babs?\b|hollow|leg raise|knee raise|carry|farmer"
             r"|russian twist|\bcore\b"),
    ("pull", r"pull ?ups?|chin ?ups?|pull ?down|\brows?\b|rowing|face pull|\bcurls?\b|\bpull\b"),
    ("push", r"bench|push ?ups?|press ?ups?|\bpress\b|\bdips?\b|\bfly\b|\bflyes\b|triceps|lateral raise|front raise"
             r"|\bpush\b"),
)
_WARM_UP = re.compile(r"\bwarm ?up\b")
#: A lift loaded high enough, safely enough and evenly enough for one all-out rep: a bar or a machine, both sides
#: at once. The rest are estimated from their sets and never offered a test.
_MAX_MOVEMENTS: frozenset[Movement] = frozenset({"squat", "hinge", "push", "pull"})
_NO_MAX = re.compile(r"(single|one) (leg|arm)|kettlebell|dumbbell|\bdb\b|\bkb\b|goblet|bridge|\bswings?\b|\bcurls?\b"
                     r"|raise|\bfly\b|\bflyes\b|triceps|back extension|good morning|romanian|\brdl\b|face pull")
#: The movements whose sets say something of a one rep max: large lifts, not a heel raise or a drill.
ESTIMATED: frozenset[Movement] = _MAX_MOVEMENTS | {"single_leg"}


class ExerciseKind(NamedTuple):
    movement: Movement
    warm_up: bool
    #: Whether a one rep max test fits the exercise.
    testable: bool

    @property
    def body_part(self) -> BodyPart:
        return BODY_PART[self.movement]


@lru_cache(maxsize=2048)
def kind_of(exercise_id: str | None, title: str) -> ExerciseKind:
    """The kind of the exercise ``exercise_id`` (its stable id, in any namespace) named ``title``."""
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", f"{title} {exercise_id or ''}".lower()).split())
    movement = next((name for name, words in _MOVEMENTS if re.search(words, text)), "other")
    warm_up = _WARM_UP.search(text) is not None
    return ExerciseKind(movement, warm_up,
                        movement in _MAX_MOVEMENTS and not warm_up and _NO_MAX.search(text) is None)
