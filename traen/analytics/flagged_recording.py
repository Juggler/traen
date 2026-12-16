"""How every read says a recording flagged as a glitch, and the flag's recorded reason it names
(WP34's wording rules; what a flag is and does: ``traen.db.models.ActivityFlag``).

The words are said once, here: a refusal of one flagged recording (:func:`flagged_refusal`), a count a
read left out (:func:`flagged_count_sentence`), the mark a table row carries (:data:`FLAGGED_MARK`) and
the legends that explain it, the note on a read of one recording (:data:`FLAGGED_SUBJECT_NOTE`) and what
``activity_detail`` says (:func:`flagged_detail`). :func:`flag_reason` reads the live flag's reason, the
one read of the table outside its writer (``traen.sync.activity_flags``), which ``confined-names``
allows here and ``activity-flag-kept`` holds to reading, never writing.

They sit in the analytics, beside the reads that print them, and not in ``traen.sync`` with the flag's
writes: a read is below the services, and imports none of them.
"""

from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from traen.db.models import ActivityFlag, ActivityResult, RawActivity

#: What the athlete's Claude may do with a flagged recording, and who takes a flag back: said once, in
#: every sentence about one (WP34's wording rules 3 and 4).
_WHAT_STILL_COUNTS = "its time, distance and load still count"
_WHAT_NEXT = (
    "treat its efforts as unknown: use another recording or test, or ask the athlete; only the operator "
    "takes a flag back (`traen unflag`), no tool can"
)


def flagged_refusal(reason: str | None) -> str:
    """Why a reader refuses one flagged recording, in words: the flag and its recorded reason (never a bare
    code, never "the transform flagged", and not presented as the athlete's own words, since the operator
    may have written it), what still counts, and what Claude may do instead."""
    said = f' (the recorded reason: "{reason}")' if reason else ""
    return (
        f"this recording is flagged as a glitch{said}, so its efforts are no evidence; "
        f"{_WHAT_STILL_COUNTS}; {_WHAT_NEXT}"
    )


def flagged_count_sentence(count: int, where: str, *, keys: list[str] | None = None) -> str:
    """A count of flagged recordings a read left out, apart from any transform artefact, naming each by its
    ``activity_key`` where the read has them, so Claude need not probe every session. A count names no
    reason: ``activity_detail`` on each recording says it is flagged, and the operator's ``traen flags``
    lists the reasons (never the CLI alone: the athlete's Claude cannot run it)."""
    noun, counts = ("recording", _WHAT_STILL_COUNTS) if count == 1 else (
        "recordings", _WHAT_STILL_COUNTS.replace("its ", "their ")
    )
    named = f" ({', '.join(keys)})" if keys else ""
    return (
        f"{count} {noun} flagged as a glitch{named} {where}: {counts}; "
        "activity_detail on each says it is flagged (the operator's `traen flags` lists the reasons)"
    )


#: The mark a table row of a flagged recording carries in its title cell (``flagged_row_legend`` says it).
FLAGGED_MARK = "[flagged as a glitch]"


def flagged_row_legend(what: str) -> str:
    """What a table's legend says of a row marked :data:`FLAGGED_MARK`: every measured cell of it comes from a
    recording flagged as a glitch, ``what`` the table does with it, what still counts, and where the reason
    is."""
    return (
        f"a title marked {FLAGGED_MARK} is a recording flagged as a glitch: every measured cell of its row comes "
        f"from it, so read them as unknown; it is {what}; {_WHAT_STILL_COUNTS}; activity_detail says why "
        "(the operator's `traen flags` lists the reasons)."
    )


#: What a read of one recording (``session_context``, ``session_structure``, ``session_stats``: their ``flagged``
#: field) says when that recording is flagged: these reads show its own values rather than leaving them out, so
#: they are read as unknown (the finish list's science pre-review R1, item 6).
FLAGGED_SUBJECT_NOTE = (
    f"{FLAGGED_MARK} read this recording's measured values as unknown; {_WHAT_STILL_COUNTS}; a threshold "
    "declared from it stays as declared; activity_detail says why."
)


def flagged_day_legend(keys: list[str]) -> str:
    """The legend of a day table whose sessions cell carries :data:`FLAGGED_MARK` (the overview's daily
    section): the day's sums include the flagged recordings, named by ``activity_key``, and still count
    (R1 item 6; not :func:`flagged_row_legend`, whose "every measured cell of its row" a day cell is not)."""
    return (
        f"a day marked {FLAGGED_MARK} holds a recording flagged as a glitch ({', '.join(keys)}): "
        f"{_WHAT_STILL_COUNTS} in the day; activity_detail says why."
    )


def flagged_includes_legend(keys: list[str]) -> str:
    """The legend of a table whose row carries :data:`FLAGGED_MARK` when it includes a flagged recording,
    alone or folded with others (the overview's every-session section), naming each by ``activity_key``
    (R1 item 6)."""
    return (
        f"a row marked {FLAGGED_MARK} includes a recording flagged as a glitch ({', '.join(keys)}): read its "
        f"measured cells as unknown; {_WHAT_STILL_COUNTS}; activity_detail says why."
    )


def flagged_detail(reason: str | None, declared: list[str] | None = None) -> str:
    """What ``activity_detail`` says of a flagged recording, in place of the bare code: the flag and its recorded
    reason, what leaves the records and evidence, the one exception (a threshold declared from it stays as
    declared, owner choice 3), naming each such declaration (``declared``: "<anchor> <value>, declared on
    <date>"), what still counts, and what Claude may do."""
    said = f' (the recorded reason: "{reason}")' if reason else ""
    named = "".join(f"; {item} from it, which stays as declared" for item in declared or ())
    return (
        f"this recording is flagged as a glitch{said}: its efforts are left out of every best, record, "
        f"threshold, test review and trend, except a threshold declared from it, which stays as declared{named}; "
        f"{_WHAT_STILL_COUNTS}; {_WHAT_NEXT}"
    )


def flag_reason(db: Session, activity: ActivityResult) -> str | None:
    """The live flag's reason on the recording ``activity`` is a transform of, or None when no flag stands."""
    return db.execute(
        select(ActivityFlag.reason)
        .join(
            RawActivity,
            and_(
                RawActivity.provider == ActivityFlag.provider,
                RawActivity.provider_activity_id == ActivityFlag.provider_activity_id,
            ),
        )
        .where(RawActivity.id == activity.raw_activity_id, ActivityFlag.unflagged_at.is_(None))
        .limit(1)
    ).scalar_one_or_none()
