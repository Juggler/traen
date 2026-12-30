"""The reader's answer, step by step, and what code holds of it before a coach reads it.

One JSON shape serves all three steps (:data:`SCHEMA`: a request whose shape changed would not read the cache the last
one wrote), and a step leaves empty what it was not asked for. :func:`sift` and :func:`withdraw` then hold the points
to what the rule in ``traen.opinion.reader`` says and code can see:

- a ``material`` point names its test, what was read and what to watch for;
- a dose point gives the sport and both figures, completed and drafted;
- a dose "too low" is no material point in a return or a taper, where less than the athlete could do is a choice;
- an evidence point names a theme the reader opened in this reading, and a grade of Strong or Moderate;
- at most one ``choice`` of the reader's own;
- a point is withdrawn only for a fact, a record or a finding the reader names.

A point the reader called ``material`` that misses one of these is kept as a ``choice`` that says what it is short of
(``short_of``), never dropped: a missing field is no reason to lose what may be a real problem. That a point passes says
nothing about whether it is right: the coach judges that. What bounds the tests is in E-S333.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

#: The tests a material point can meet (E-S333); ``none`` for a choice.
Test = Literal["limit", "present", "dose", "purpose", "date", "evidence", "none"]
#: The grades a finding can make a point material with.
FIRM_GRADES = ("Strong", "Moderate")
Grade = Literal["Strong", "Moderate", "Weak", "Disputed", "Untested", ""]
#: The decisions in which "too little" is a choice.
EASY_DECISIONS = ("taper", "return")
#: The most characters kept of one text, and of the points and list entries kept.
MAX_CHARS = 900
MAX_POINTS, MAX_LISTED = 6, 12

Text = Annotated[str, StringConstraints(strip_whitespace=True)]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class View(_Shape):
    """The reader's own view, written before it knows the draft."""

    stands: Text
    aim: Text
    load: Text
    key_sessions: Text
    unknown: list[Text]


class Point(_Shape):
    """One difference between the draft and what the reader read or would do."""

    weight: Literal["material", "choice"]
    test: Test
    about: Text
    read: Text
    stake: Text
    smallest_change: Text
    watch: Text
    watch_by: Text
    sport: Text
    completed: Text
    drafted: Text
    direction: Literal["too_much", "too_little", ""]
    theme: Text
    grade: Grade

    @field_validator("watch_by")
    @classmethod
    def _a_day_or_none(cls, value: str) -> str:
        """An ISO day, or nothing: a day that does not read is no day to watch by."""
        try:
            return dt.date.fromisoformat(value).isoformat()
        except ValueError:
            return ""

    @field_validator("theme")
    @classmethod
    def _a_themes_name(cls, value: str) -> str:
        """The theme without its file's ending."""
        return value.removesuffix(".md")


class Withdrawal(_Shape):
    """A point the coach's reasons settled: its number, and what they gave that the reader did not have."""

    point: int
    gives: Literal["fact", "record", "finding", ""]
    what: Text


class Answer(_Shape):
    """What the reader answers at every step (:data:`SCHEMA`)."""

    view: View
    points: list[Point]
    withdrawn: list[Withdrawal]
    checked: list[Text]
    not_verified: list[Text]


def _string(description: str = "", **more: Any) -> dict[str, Any]:
    return {"type": "string", **({"description": description} if description else {}), **more}


def _object(**properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _list(items: dict[str, Any], description: str) -> dict[str, Any]:
    return {"type": "array", "items": items, "description": description}


#: :class:`Answer` as the request states it (the API takes no bounds in it; they are :func:`sift`'s).
SCHEMA: dict[str, Any] = _object(
    view=_object(
        stands=_string("Step 1: where the athlete stands now."),
        aim=_string("Step 1: what this block, taper or return should do."),
        load=_string("Step 1: where the weekly load goes, by sport, from what they have completed."),
        key_sessions=_string("Step 1: the key sessions and where they go."),
        unknown=_list(_string(), "Step 1: what you could not find out and would ask."),
    ),
    points=_list(_object(
        weight=_string(enum=["material", "choice"]),
        test=_string("The test a material point meets; none for a choice.",
                     enum=["limit", "present", "dose", "purpose", "date", "evidence", "none"]),
        about=_string("What in the draft it is about."),
        read=_string("What you read, and the tool, item, session, date or theme it came from."),
        stake=_string("What the athlete stands to lose or risk and how sure that is; for a choice, what each option "
                      "gives up."),
        smallest_change=_string("The smallest change that would settle it."),
        watch=_string("If the draft stays as it is, what to watch for."),
        watch_by=_string("By when: an ISO date."),
        sport=_string("dose: the sport."),
        completed=_string("dose: what they completed, with its unit and weeks."),
        drafted=_string("dose: what the draft asks for, in the same unit, and for how many weeks."),
        direction=_string("dose: too_much or too_little.", enum=["too_much", "too_little", ""]),
        theme=_string("evidence: the theme you opened."),
        grade=_string("evidence: the finding's grade.",
                      enum=["Strong", "Moderate", "Weak", "Disputed", "Untested", ""]),
    ), "Step 2: where the draft differs."),
    withdrawn=_list(_object(
        point={"type": "integer", "description": "The point's number."},
        gives=_string("What the reasons gave that you did not have.", enum=["fact", "record", "finding", ""]),
        what=_string("That fact, record or finding."),
    ), "Step 3: the points you withdraw."),
    checked=_list(_string(), "Step 2: what you checked, a few words each."),
    not_verified=_list(_string(), "Step 2: what the draft rests on that you could not verify."),
)


class KeptPoint(BaseModel):
    """A point as traen keeps it and a coach reads it. ``n`` is its number in every later step; ``test`` is None on a
    choice, ``short_of`` says why a point the reader called material is not held as one (:func:`short_of`), and the
    fields a point does not use are None."""

    n: int
    weight: Literal["material", "choice"]
    test: str | None = None
    short_of: str | None = None
    about: str
    read: str
    stake: str
    smallest_change: str | None = None
    watch: str | None = None
    watch_by: dt.date | None = None
    dose: str | None = None
    evidence: str | None = None
    withdrawn_because: str | None = None

    @property
    def stands(self) -> bool:
        return self.withdrawn_because is None


class Report(BaseModel):
    """A finished second opinion, as ``second_opinions.report`` holds it. ``reasons_read`` is False when the last step
    failed: the points then stand without the coach's reasons having been read."""

    own_view: View
    points: list[KeptPoint]
    reasons_read: bool = True
    checked: list[str]
    not_verified: list[str]

    def counts(self) -> dict[str, int]:
        """The row's counts: material points and choices that stand, and points withdrawn."""
        standing = [p.weight for p in self.points if p.stands]
        return {"material": standing.count("material"), "choices": standing.count("choice"),
                "withdrawn": len(self.points) - len(standing)}


def _cut(value: str) -> str:
    return value if len(value) <= MAX_CHARS else value[:MAX_CHARS].rsplit(" ", 1)[0] + "…"


def listed(values: list[str]) -> list[str]:
    """A list of short texts as it is kept: the empty ones left out, at most :data:`MAX_LISTED`."""
    return [_cut(v) for v in values if v][:MAX_LISTED]


def kept_view(view: View) -> View:
    return View(stands=_cut(view.stands), aim=_cut(view.aim), load=_cut(view.load),
                key_sessions=_cut(view.key_sessions), unknown=listed(view.unknown))


def short_of(point: Point, *, decision: str, opened: set[str]) -> str | None:
    """What a point the reader calls material is short of, by what code can see of its test (the module docstring);
    None when it is short of nothing. ``opened`` is the themes it read in this reading."""
    if point.test == "none":
        return "it names no test"
    if not point.watch:
        return "it does not say what to watch for"
    if point.test == "dose":
        if not (point.sport and point.completed and point.drafted and point.direction):
            return "it does not give the sport, both figures and which way they differ"
        if point.direction == "too_little" and decision in EASY_DECISIONS:
            return "doing less than they could is a way to coach here"
    if point.test == "evidence":
        if point.theme not in opened:
            return "the reader did not open the theme it names"
        if point.grade not in FIRM_GRADES:
            return "its finding is not graded Strong or Moderate"
    return None


def sift(points: list[Point], *, decision: str, opened: set[str]) -> list[KeptPoint]:
    """The points as they are kept, numbered from 1: the material ones, then those called material that are short of
    something, then one choice of the reader's own. An entry that says nothing about the draft is left out."""
    said = [p for p in points if p.about and p.read]
    called = [(p, short_of(p, decision=decision, opened=opened)) for p in said if p.weight == "material"]
    held = [*((p, short) for p, short in called if short is None), *((p, short) for p, short in called if short)]
    kept = [*held[:MAX_POINTS], *[(p, None) for p in said if p.weight == "choice"][:1]]
    return [_kept(n, p, short) for n, (p, short) in enumerate(kept, 1)]


def _kept(n: int, p: Point, short: str | None) -> KeptPoint:
    material = p.weight == "material" and short is None
    dose = f"{p.sport}: completed {p.completed}; draft {p.drafted}" if p.sport and p.completed and p.drafted else None
    evidence = f"{p.theme} ({p.grade})" if p.theme and p.grade else None
    return KeptPoint(
        n=n, weight="material" if material else "choice", test=p.test if material else None, short_of=short,
        about=_cut(p.about), read=_cut(p.read), stake=_cut(p.stake), smallest_change=_cut(p.smallest_change) or None,
        watch=_cut(p.watch) or None, watch_by=dt.date.fromisoformat(p.watch_by) if p.watch_by else None,
        dose=_cut(dose) if dose else None, evidence=evidence)


def withdraw(points: list[KeptPoint], withdrawn: list[Withdrawal]) -> list[KeptPoint]:
    """The points after the reasons: one is withdrawn when its entry names the fact, record or finding that settled it.
    It stays in the list, with that reason."""
    settled = {w.point: f"{w.gives}: {_cut(w.what)}" for w in withdrawn if w.gives and w.what}
    return [p.model_copy(update={"withdrawn_because": settled.get(p.n)}) for p in points]
