"""What an exercise trains, read from its id and name: its movement, its body part, whether it is a warm-up, whether
its sets say what could be lifted once, and whether a one rep max test fits it (WORKLOG D317, E-S304).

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

#: In this order: what an exercise is for before what it looks like ("calf massage", "sled push"), and the longer name
#: before the word inside it ("leg press" before "press", "split squat" before "squat").
_MOVEMENTS: tuple[tuple[Movement, str], ...] = (
    ("knee", r"(leg|knee) extension|(leg|hamstring) curl|nordic|(glute ham|ghd) raise|hamstring walk ?outs?"),
    ("mobility", r"massage|stretch|mobility|glide|slider|opener|foam roll|hip switch|\bcars\b|(leg|arm) swings?"),
    ("ankle_foot", r"tibialis|\btib\b|dorsiflexion|plantar ?flexion|inversion|eversion|short foot|\barch\b|towel curl"
                   r"|\btoe\b(?=.*(yoga|curl|raise|spread))"),
    ("calf", r"(heel|calf) (raise|drop)|soleus|\bcalf\b|\bcalves\b"),
    ("hinge", r"deadlift|\brdl\b|romanian|hip thrust|(glute|hamstring|single leg|hip) bridge|good morning|\bswings?\b"
              r"|back extension|hyper(extension)?s?\b|(rack|block|clean) pull|pull through|jefferson|\bcleans?\b"
              r"|\bsnatch\b"),
    ("single_leg", r"split squat|bulgarian|lunge|step (up|down)|pistol|(skater|shrimp) squat"
                   r"|(single|one|1) leg (squat|press)"),
    ("squat", r"squat|leg press|wall sit|\bsled\b|thruster"),
    ("hip", r"clam ?shell|\bclams?\b|abduct|adduct|copenhagen|(monster|band|lateral) walk|fire hydrant"
            r"|(glute|leg|donkey|hip) kick ?backs?|donkey kick|(straight|side lying) leg raise|\bhip\b(?!.*\brow\b)"),
    ("core", r"plank|dead ?bug|bird ?dog|pallof|crunch|sit ?up|\babs?\b|hollow|leg raise|knee raise|carry|farmer"
             r"|russian twist|toes to bar|\bv ?ups?\b|mountain climber|superman|bear crawl|wood ?chop|roll ?out"
             r"|\bl sit\b|\bcore\b"),
    ("pull", r"pull ?ups?|chin ?ups?|pull ?downs?|pull ?over|pull apart|\brows?\b|rowing|face pull|\bcurls?\b|shrug"
             r"|(reverse|rear delt) fl(y|ye|ie)s?\b|(external|internal) rotation|\bpull\b"),
    ("push", r"bench|push ?ups?|press ?ups?|\bpress\b|push ?down|\bdips?\b|\bfl(y|ye|ie)s?\b|triceps?|skull ?crusher"
             r"|pec deck|(lateral|front) raise|\bpush\b"),
)
#: Not "(after warm-up)", which is the main work.
_WARM_UP = re.compile(r"(?<!after )\bwarm ?up\b")
#: The movements whose sets stand for a one rep max, less the names below them: one leg or arm alone, the body as most
#: of the load, a light implement or a throw, which the curve says nothing of (E-S304).
_ESTIMATED: frozenset[Movement] = frozenset({"squat", "hinge", "push", "pull", "knee"})
_NO_ESTIMATE = re.compile(
    r"\b(single|one|1) (leg|arm)\b|goblet|kettlebell|\bkb\b|\bbands?\b|banded|\bswings?\b|jump|raise|bridge|nordic"
    r"|(push|press|pull|chin) ?ups?\b|\bdips?\b|inverted|\bfl(y|ye|ie)s?\b|face pull|pull (apart|through|over)|pullover"
    r"|extension(?<!leg extension)(?<!knee extension)|hyper|\bcleans?\b|snatch|thruster|push press|\bsled\b|wall sit"
    r"|walk|rotation|slider|\bhold\b|renegade|jefferson|sissy|\bair\b|rowing|high pull")
#: The lifts a one rep max test fits, by name, so a name nobody thought of is refused: a bar or a machine, both sides
#: at once, and steady at a weight done once. Not the bent-over row: nothing in ``science/`` supports a max there.
_TESTABLE = re.compile(
    r"\b(back|front|box|hack|smith|smith machine|barbell) squat|\bleg press\b"
    r"|\b(conventional|sumo|trap bar|hex bar|barbell) deadlift"
    r"|^deadlifts?\b|hip thrust|bench press|\b(chest|overhead|shoulder|military) press\b|\blat pull ?down"
    r"|\b(seated|chest supported)( cable)? row\b")
_NO_TEST = re.compile(r"dumbbell|\bdbs?\b|stiff|straight (leg|arm)|romanian|deficit|close grip|\bto\b")


class ExerciseKind(NamedTuple):
    movement: Movement
    warm_up: bool
    #: Whether its sets stand for a one rep max.
    estimated: bool
    #: Whether a one rep max test fits the exercise.
    testable: bool

    @property
    def body_part(self) -> BodyPart:
        return BODY_PART[self.movement]


@lru_cache(maxsize=2048)
def kind_of(exercise_id: str | None, title: str) -> ExerciseKind:
    """The kind of the exercise ``exercise_id`` (its stable id, in any namespace) named ``title``."""
    name, text = _words(title), _words(f"{title} {(exercise_id or '').rpartition(':')[2]}")
    movement = next((movement for movement, words in _MOVEMENTS if re.search(words, text)), "other")
    warm_up = _WARM_UP.search(text) is not None
    estimated = movement in _ESTIMATED and not warm_up and _NO_ESTIMATE.search(text) is None
    testable = estimated and _TESTABLE.search(name) is not None and _NO_TEST.search(text) is None
    return ExerciseKind(movement, warm_up, estimated, testable)


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())
