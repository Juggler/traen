"""Boundary models for the athlete-input channel's READ side.

``list_interactions`` is the one read of what the athlete said through the dashboard
and through their own Claude: the check-ins scheduled for them, their answers, their
comments on planned sessions, and their session reports, plus two flags over their own
words. Every answer carries the question it answers (issue #215): a stored ``"1"``
reads as a low score on a ``scale_0_10`` check-in and as nothing at all on its own.

The question's ``prompt`` and ``kind`` travel WITH the answer, read in the same query.
Both are nullable, and that is the honest representation rather than a defect:
``answers.question_id`` is a plain foreign key to ``questions.id`` (unique per row, not
per athlete), and the questions side of the join is RLS-scoped like every other read —
so a question that is not visible in the caller's scope yields ``None`` for both. The
answer is still returned. Dropping it would hide a self-report the athlete actually
made, and inventing a prompt for it would be worse than saying nothing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.schemas.session_report import SessionReportView

CheckInStatus = Literal["active", "pending", "ended"]


class CheckIn(BaseModel):
    """One check-in question and its window, as the athlete's calendar sees it today."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="Stable check-in handle (q_…) — the id the check-in verbs take.")
    prompt: str = Field(description="The question as the athlete sees it.")
    kind: str = Field(description="How it is answered: 'scale_0_10', 'bool' (yes/no) or 'text'.")
    active_from: str = Field(description="First day it is asked (ISO date).")
    active_to: str = Field(description="Last day it is asked (ISO date).")
    why: str | None = Field(default=None, description="The line shown under the question, when there is one.")
    look_when: str | None = Field(default=None, description=(
        "The answer the app's coach looks at before its weekly review ('>=N', '<=N', 'yes' or 'no'), when its coach "
        "set one."
    ))
    status: CheckInStatus = Field(description="Against the athlete's today: before, inside or after the window.")
    asked: str = Field(description=(
        "How it is asked: 'daily', 'on <sport>[/<workout type>] session days', or 'not asked: an older one-off, "
        "not on Today' (then it lists no unanswered days, and none were asked)."
    ))
    missing_days: list[str] = Field(
        default_factory=list,
        description=(
            "Asked days in the read's range and before today with no answer (for a session check-in: its session "
            "was done) — recorded as missing, never read as a zero or an all-clear."
        ),
    )
    not_done_days: list[str] | None = Field(
        default=None,
        description=(
            "A session check-in's unanswered asked days whose planned session no activity completes "
            "(traen.plan.completion): a stored link within 7 days of its day, or an unlinked same-day activity "
            "of its sport."
        ),
    )
    next_asked: str | None = Field(
        default=None,
        description="A session check-in's next asked day after today: the next matching planned session, if any.",
    )


class InteractionAnswer(BaseModel):
    """One athlete answer, carrying the question it answers.

    ``question_id`` remains the stable handle — what the check-in verbs take and what
    pairs an answer with the question row. ``prompt`` and ``kind`` are the question's
    own, never a reconstruction.
    """

    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(description="Stable question handle (q_…).")
    date: str = Field(description="ISO date the answer is FOR (not when it was typed).")
    value: str = Field(description="The athlete's answer, stored verbatim as text.")
    prompt: str | None = Field(
        description=(
            "The question as the athlete saw it. None when the question is not visible in "
            "this athlete's scope — the answer is kept and its text is never guessed."
        )
    )
    kind: str | None = Field(
        description=(
            "How to read `value`: 'scale_0_10' (0-10), 'bool' (yes/no) or 'text'. None when the "
            "question is not visible in this athlete's scope."
        )
    )
    given_on: str | None = Field(
        default=None,
        description=(
            "Day the athlete gave or last changed this answer, when not `date` (a late answer or a correction)."
        ),
    )


class InteractionComment(BaseModel):
    """One free-text comment the athlete left on a planned session, with that session."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(description="The comment's row id.")
    session_id: str = Field(description="The planned session the comment is attached to (s_…).")
    session_date: str | None = Field(
        default=None, description="That session's planned date (ISO); None when the session is gone."
    )
    session_title: str | None = Field(default=None, description="That session's title; None when it is gone.")
    sport: str | None = Field(default=None, description="That session's sport; None when it is gone.")
    body: str = Field(description="The athlete's own words, verbatim.")
    created_at: str = Field(description="ISO-8601 UTC instant the comment was written.")


class InteractionSessionReport(SessionReportView):
    """The athlete's report on one activity in the window, with the activity it is about."""

    date: str = Field(description="The activity's day on the athlete's calendar (ISO).")
    sport: str = Field(description="The activity's sport.")
    title: str | None = Field(default=None, description="The activity's title.")


WordFlagKind = Literal["health", "energy"]
WordFlagSource = Literal["comment", "answer", "session_report"]


class WordFlag(BaseModel):
    """Words in the athlete's own text, English or Danish, that report a health problem
    (illness, fever, pain, an injury, a red flag such as palpitations or fainting) or an
    energy-availability warning sign (a missed period, weight loss, dizziness) — each
    skipped where its clause negates it ("no fever", "pain-free", "pain 0/10", "ingen
    smerter") or it is training talk ("the pain cave"). A pointer to read the item,
    never a finding."""

    model_config = ConfigDict(extra="forbid")

    flag: WordFlagKind
    date: str = Field(description="The day of the item: a comment's writing day, an answer's or activity's day.")
    source: WordFlagSource
    ref: str = Field(description="The item: a comment id, a question id (with `date`), or an activity key.")
    words: list[str] = Field(description="The words or phrases found, lower-cased, as the athlete wrote them.")


class InteractionsView(BaseModel):
    """The athlete's own input over a window: check-ins, answers, comments on planned
    sessions, session reports, and the flags over their words."""

    model_config = ConfigDict(extra="forbid")

    since: str | None = Field(default=None, description="The window's first day (ISO); None reads everything.")
    # First after the window, ahead of the items it points at: the athlete-notes skill's science
    # pre-review asked for it (the field order is the tool's key order).
    flags: list[WordFlag] = Field(default_factory=list)
    check_ins: list[CheckIn] = Field(default_factory=list)
    answers: list[InteractionAnswer] = Field(default_factory=list)
    comments: list[InteractionComment] = Field(default_factory=list)
    session_reports: list[InteractionSessionReport] = Field(default_factory=list)
