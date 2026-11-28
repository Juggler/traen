"""The closed statistics vocabulary of the session toolkit (epic #318, #320).

``session_stats`` answers "summarise this channel over this segment" with a
CLOSED set of statistics, each named for what it measures. The set is a
``Literal`` so an invented member is refused at the boundary, and the four
parameterised members take their parameter through :class:`StatSpec` — a typed
field each.

**The tools take a statistic as TEXT** (:data:`StatText`, the MCP pivot): the
label a result row already carries (:meth:`StatSpec.key`) — ``mean``,
``value_at(120)``, ``time_above(250)``, ``time_in_band``, ``time_in_band(240..260)``,
``time_in_band(±10%)`` — parsed back into the spec by :meth:`StatSpec.parse` and
validated by it before the tool runs. The object form cost every tool that takes
a spec some 1,400 characters of schema in every conversation; the text form costs
a string, and an invented member or a misplaced parameter is refused exactly as
before. The text is bounded (:data:`MAX_STAT_TEXT_CHARS`) and parsed in linear
time, because it arrives from a model and is validated on the server's event loop.

**The grammar is published as a pattern** (the toolkit evaluation's item 5,
2026-10-17): :data:`STAT_TEXT_PATTERN`, on each statistic ``session_stats`` takes
(:data:`StatTextWithPattern`), so a model is shown the forms and a strict client can
check one before the call. It is built from the forms the parser reads by
(``_PARAMETER_FORMS``), so the two cannot drift: it is the canonical text — lowercase,
no spaces — which the parser also takes in any case and with spaces between its
tokens. A number is written as a key prints one (``-2.5``, ``1e-05``, not ``.5`` or
``5.``).

It is a boundary schema, so it sits at the bottom of the dependency stack: the tool
module that publishes it (``traen/app/tools/session_analysis.py``) and the toolkit's
reads (``traen/analytics/session_analysis/``) both import it from here.

The members, with what each returns for one segment x channel:

- ``mean``, ``median``, ``min``, ``max`` — over the observed samples.
- ``sd`` — the sample standard deviation (n − 1); ``cv`` — sd / mean as a
  percent. Both need at least two samples (``insufficient_n`` otherwise).
- ``slope_per_min`` — the least-squares slope of the value against time, in
  the channel's unit per minute, over the observed samples at their real
  times (a gap does not compress time).
- ``first_half_mean``, ``second_half_mean`` — the means over the two time
  halves of the window; ``quartile_means`` — the four time quarters, as a
  list (a quarter with no sample is ``null``).
- ``value_at(t_s)`` — the sample in the segment's own bin containing ``t_s``
  seconds after its start, else its edge bin; ``t_s`` equal to the segment's
  length reads its last bin, and past it is ``outside_window``
  (``windows.bin_at``).
- ``time_in_band`` — seconds (and the share of observed samples) inside a
  band: the segment's PRESCRIBED target when no ``low``/``high`` is given —
  a percent-of-anchor or offset target ± ``tolerance_pct`` (default the
  comparator's ``TARGET_TOLERANCE_PCT``), a zone target's own bounds — or an
  explicit ``low``..``high`` band in the channel's unit.
- ``time_above(x)``, ``time_below(x)`` — seconds (and share) strictly above /
  below ``x`` in the channel's unit.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, WithJsonSchema, model_validator

StatName = Literal[
    "mean",
    "median",
    "min",
    "max",
    "sd",
    "cv",
    "slope_per_min",
    "first_half_mean",
    "second_half_mean",
    "value_at",
    "time_in_band",
    "time_above",
    "time_below",
    "quartile_means",
]

#: The vocabulary as a tuple, in the order the docstring lists it — for tests
#: that walk every member and for the tool docstring that names them.
STAT_NAMES: tuple[str, ...] = (
    "mean",
    "median",
    "min",
    "max",
    "sd",
    "cv",
    "slope_per_min",
    "first_half_mean",
    "second_half_mean",
    "value_at",
    "time_in_band",
    "time_above",
    "time_below",
    "quartile_means",
)

#: The members that take a parameter, and which fields carry it.
PARAMETERISED: dict[str, tuple[str, ...]] = {
    "value_at": ("t_s",),
    "time_above": ("x",),
    "time_below": ("x",),
    "time_in_band": ("low", "high", "tolerance_pct"),
}

#: The longest statistic text a tool accepts, checked before any parsing. Every key
#: :meth:`StatSpec.key` prints for a spec the text form can express fits (an explicit
#: band of two full-precision floats is 64 characters; a real one is under 40). The text
#: arrives from a model and is validated on the server's event loop
#: (``validated_arguments`` runs in the async tool handler), so its length must not be
#: the model's choice.
MAX_STAT_TEXT_CHARS = 80

# The text form (:meth:`StatSpec.parse`): ``NAME`` or ``NAME(PARAMETER)``, the
# parameter in the form :meth:`StatSpec.key` prints it. Each pattern is full-matched
# against stripped, lowercased text, and no two of its ``\s*`` can meet over one run of
# whitespace: two that can (``\s*`` on both sides of an optional group) try every
# split of the run before failing, which is quadratic in its length. Each ``\s*`` in a
# parameter form is where a caller may put spaces between tokens; the published pattern
# (:data:`STAT_TEXT_PATTERN`) leaves them out. ASCII digits only (``\d`` also matches
# other scripts' digits). A number as :func:`_number` prints one: digits, a decimal part
# with digits after the point, an exponent. The sign's class escapes its hyphen
# (``[+\-]``): ECMA-262's unicode-sets mode (the ``v`` flag) refuses a whole pattern with
# an unescaped hyphen at a class's edge, and this one is published.
_NUMBER = r"[+\-]?[0-9]+(?:\.[0-9]+)?(?:e[+\-]?[0-9]+)?"
_SECONDS = "[0-9]+"
_BAND = rf"({_NUMBER})\s*\.\.\s*({_NUMBER})"
_TOLERANCE = rf"(?:target)?\s*(?:±\s*|\+/?-\s*)?({_NUMBER})\s*%"
_TEXT_RE = re.compile(r"(?P<name>[a-z_]+)\s*(?:\((?P<arg>[^()]*)\))?")

#: What a parameter form sets on the spec, from its match (the member's name for a refusal).
_Fields = Callable[[re.Match[str], str], dict[str, object]]

#: Each member's forms between its parentheses — the one statement of which member takes
#: which parameter: :meth:`StatSpec.parse` reads a text by it, and
#: :data:`STAT_TEXT_PATTERN` publishes it. ``""`` is no parameter: the member bare, or with
#: empty parentheses. A member not listed takes none (``_BARE``).
_PARAMETER_FORMS: dict[str, tuple[tuple[str, _Fields], ...]] = {
    "value_at": ((_SECONDS, lambda match, name: {"t_s": int(match[0])}),),
    "time_above": ((_NUMBER, lambda match, name: {"x": _finite(match[0], name)}),),
    "time_below": ((_NUMBER, lambda match, name: {"x": _finite(match[0], name)}),),
    "time_in_band": (
        ("", lambda match, name: {}),
        ("target", lambda match, name: {}),
        (_BAND, lambda match, name: {"low": _finite(match[1], name), "high": _finite(match[2], name)}),
        (_TOLERANCE, lambda match, name: {"tolerance_pct": _finite(match[1], name)}),
    ),
}
_BARE: tuple[tuple[str, _Fields], ...] = (("", lambda match, name: {}),)
_FORM_RE = {form: re.compile(form) for forms in (*_PARAMETER_FORMS.values(), _BARE) for form, _ in forms}

#: What a member takes, said when its parameter is none of its forms.
_TAKES: dict[str, str] = {
    "value_at": "value_at takes whole seconds after the segment's start, e.g. value_at(120)",
    "time_above": "time_above takes a number in the channel's unit, e.g. time_above(250) or time_above(0.5)",
    "time_below": "time_below takes a number in the channel's unit, e.g. time_below(250) or time_below(0.5)",
    "time_in_band": (
        "time_in_band takes nothing (the prescribed target), LO..HI or ±P%, "
        "e.g. time_in_band(240..260) or time_in_band(±10%)"
    ),
}


def _forms(name: str) -> tuple[tuple[str, _Fields], ...]:
    return _PARAMETER_FORMS.get(name, _BARE)


def _either(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else "(?:" + "|".join(parts) + ")"


def _text_pattern() -> str:
    """:data:`_PARAMETER_FORMS` as one pattern: every member that may stand bare, with or
    without empty parentheses, then each member with each of its parameter forms (members
    with the same forms share one alternative). A form's ``\\s*`` are left out: the pattern
    is the canonical text."""
    bare = [name for name in STAT_NAMES if any(not form for form, _ in _forms(name))]
    shared: dict[tuple[str, ...], list[str]] = {}
    for name in STAT_NAMES:
        if forms := tuple(form.replace(r"\s*", "") for form, _ in _forms(name) if form):
            shared.setdefault(forms, []).append(name)
    alternatives = [_either(bare) + r"(?:\(\))?"]
    alternatives += [_either(names) + r"\(" + _either(list(forms)) + r"\)" for forms, names in shared.items()]
    return "^(?:" + "|".join(alternatives) + ")$"


def _number(value: float) -> str:
    """``value`` as the shortest text that reads back as the same float: ``:g`` when that
    is exact (250, 0.25, -2.5), else ``repr`` (4.1666667, 1234567.0). So every key parses
    back to its spec exactly, and two parameters that differ never share a label."""
    short = f"{value:g}"
    return short if float(short) == value else repr(value)


def _finite(text: str, name: str) -> float:
    """A parsed number, refused when it overflows to infinity (``1e999``)."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{name} takes a finite number; {text} is out of range")
    return value


class StatSpec(BaseModel):
    """One requested statistic, with its parameter when it takes one."""

    # Every optional field is nullable so the spec publishes under OpenAI's strict
    # dialect (omission is null there). A parameter on a member that takes none, or
    # a missing parameter on one that needs it, is refused here — before any stream
    # is read. The docstring is the schema's description, re-sent inside every tool
    # that takes a spec (and inside every citation of one), so it stays one line.
    model_config = ConfigDict(extra="forbid")

    stat: StatName = Field(description="One member of the closed vocabulary.")
    t_s: int | None = Field(
        default=None, ge=0,
        description="value_at only: seconds after the segment's start.",
    )
    x: float | None = Field(
        default=None,
        description="time_above / time_below only: the threshold, in the channel's unit.",
    )
    low: float | None = Field(
        default=None,
        description="time_in_band only: an explicit lower bound in the channel's unit (with high).",
    )
    high: float | None = Field(
        default=None,
        description="time_in_band only: an explicit upper bound in the channel's unit (with low).",
    )
    tolerance_pct: float | None = Field(
        default=None, gt=0, le=50,
        description=(
            "time_in_band only, prescribed-target form: the half-width of the band as a percent of "
            "the resolved target (default: the comparator's 5 %). Ignored for a zone target, which "
            "has its own bounds."
        ),
    )

    @model_validator(mode="after")
    def _parameters_match_the_member(self) -> StatSpec:
        given = {name for name in ("t_s", "x", "low", "high", "tolerance_pct") if getattr(self, name) is not None}
        allowed = set(PARAMETERISED.get(self.stat, ()))
        stray = sorted(given - allowed)
        if stray:
            raise ValueError(f"{self.stat} takes no {', '.join(stray)}")
        if self.stat == "value_at" and self.t_s is None:
            raise ValueError("value_at needs t_s (seconds after the segment's start)")
        if self.stat in ("time_above", "time_below") and self.x is None:
            raise ValueError(f"{self.stat} needs x (the threshold in the channel's unit)")
        if self.stat == "time_in_band":
            if (self.low is None) != (self.high is None):
                raise ValueError("time_in_band takes low and high together, or neither (the prescribed target)")
            if self.low is not None and self.high is not None and self.low >= self.high:
                raise ValueError("time_in_band needs low < high")
            if self.low is not None and self.tolerance_pct is not None:
                raise ValueError("time_in_band: tolerance_pct applies to the prescribed target, not an explicit band")
        return self

    def key(self) -> str:
        """The label a result row carries for this spec — the member plus its parameter,
        each number as the shortest text that reads back as itself."""
        if self.stat == "value_at":
            return f"value_at({self.t_s})"
        if self.stat in ("time_above", "time_below"):
            assert self.x is not None
            return f"{self.stat}({_number(self.x)})"
        if self.stat == "time_in_band":
            if self.low is not None and self.high is not None:
                return f"time_in_band({_number(self.low)}..{_number(self.high)})"
            if self.tolerance_pct is None:
                return "time_in_band(target)"
            return f"time_in_band(target±{_number(self.tolerance_pct)}%)"
        return self.stat

    @classmethod
    def parse(cls, text: str) -> StatSpec:
        """The spec a statistic's text names — the inverse of :meth:`key`.

        ``NAME`` or ``NAME(PARAMETER)``: ``value_at(T)`` (whole seconds after the
        segment's start), ``time_above(X)`` / ``time_below(X)`` (the channel's
        unit), and ``time_in_band`` bare or ``(target)`` (the prescribed target),
        ``(LO..HI)`` (an explicit band) or ``(±P%)`` / ``(target±P%)`` (the
        prescribed target's tolerance; ``+-`` for ``±``). Every key a result row
        carries parses back to its spec. A text longer than
        :data:`MAX_STAT_TEXT_CHARS`, outside the grammar, or with a number that
        overflows raises ``ValueError`` naming what it takes; the spec's own rules
        (low < high, a tolerance in (0, 50]) then hold as they do on the object
        form.
        """
        if not isinstance(text, str):
            raise ValueError("a statistic is text, e.g. mean or value_at(120)")
        if len(text) > MAX_STAT_TEXT_CHARS:
            # Refused before any pattern runs, and never echoed.
            raise ValueError(
                f"a statistic is at most {MAX_STAT_TEXT_CHARS} characters, e.g. mean, value_at(120), "
                f"time_in_band(240..260); this one is {len(text):,}"
            )
        match = _TEXT_RE.fullmatch(text.strip().lower())
        if match is None:
            raise ValueError(
                f"{text!r} is not a statistic: write NAME or NAME(PARAMETER), e.g. mean, value_at(120), "
                "time_in_band(240..260)"
            )
        name, arg = match["name"], (match["arg"] or "").strip()
        if name not in STAT_NAMES:
            raise ValueError(f"unknown statistic {name!r}; the vocabulary is {', '.join(STAT_NAMES)}")
        for form, fields_of in _forms(name):
            if (found := _FORM_RE[form].fullmatch(arg)) is not None:
                fields = fields_of(found, name)
                break
        else:
            raise ValueError(_TAKES.get(name, f"{name} takes no parameter"))
        try:
            return cls(stat=name, **fields)
        except ValidationError as exc:
            raise ValueError(f"{text!r}: " + "; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors()))


#: The grammar a statistic's text is held to, as ``session_stats`` publishes it: the canonical
#: text — lowercase, no spaces — which :meth:`StatSpec.parse` also reads in any case and with
#: spaces between its tokens. Built from the parser's own forms (``_PARAMETER_FORMS``), and
#: written to read the same in ECMA-262 (a JSON Schema pattern's dialect, with or without its
#: ``u`` and ``v`` flags) as in Python: ``[0-9]`` rather than ``\d``, a class's hyphen escaped,
#: no named group, anchored at both ends.
STAT_TEXT_PATTERN = _text_pattern()


def _spec_from_text(value: object) -> object:
    """A tool's statistic, from its text (a Python caller may hand the spec itself)."""
    if isinstance(value, StatSpec):
        return value
    if isinstance(value, str):
        return StatSpec.parse(value)
    raise ValueError("a statistic is text, e.g. mean or value_at(120)")


#: A statistic as a tool takes it: published as a string, validated into a
#: :class:`StatSpec` before the tool runs (see the module docstring).
StatText = Annotated[StatSpec, BeforeValidator(_spec_from_text), WithJsonSchema({"type": "string"})]

#: The same, published with its grammar as the pattern (:data:`STAT_TEXT_PATTERN`):
#: ``session_stats``' statistics. ``session_compare`` (optional) keeps :data:`StatText` until it
#: is published: the pattern would cost it more than its definition cap leaves.
StatTextWithPattern = Annotated[
    StatSpec, BeforeValidator(_spec_from_text), WithJsonSchema({"type": "string", "pattern": STAT_TEXT_PATTERN}),
]
