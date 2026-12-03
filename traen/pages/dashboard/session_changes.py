"""A session's changes, as its page lists them: every stored revision, newest first, with when
(on the athlete's calendar and clock), who and why.

Built from the revisions the session page already reads once for its prediction
(``traen.analytics.prediction.scoring.session_revisions``, ``content`` deferred, scoped by
row-level security), so the list costs no second query.

- **Who** is the stored ``author``, a surface name, as the Plan page's change list names it too
  (``_text.author_label``).
- **Kind** comes from the stored rows alone, never the reason's prose: "created" for the
  session's revision 1; "removed" for a removal (``RevisionStamp.tombstone``, the shared read's
  ``drift.is_removal``: the suffix and the session's last state as its content); "restored"
  for the revision that directly follows a removal (the session was brought back, by
  ``plan_revert`` or a plain write alike); "changed"
  for everything else, a ``plan_revert`` of a session still in the plan among them.
- **The reason** is passed verbatim but for two things: the ids it cites read in words
  (``cited.in_words``, with the ``names`` the caller read), and on a tombstone only, the exact trailing
  ``" (removed)"`` the write path appends (``traen.coach.write.revisions.tombstone_session``) is dropped,
  since the kind already says it; empty after that, the change has no reason. Every other suffix
  stays, ``" (revert to rN)"`` included. The screen renders the reason as text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from traen.analytics.prediction.scoring import RevisionStamp
from traen.pages.dashboard._text import author_label
from traen.pages.dashboard.cited import in_words
from traen.plan.drift import TOMBSTONE_SUFFIX
from traen.schemas.dashboard import SessionChange
from traen.timezone import athlete_zone

#: What the write path appends to a removal's reason (``f"{reason} {TOMBSTONE_SUFFIX}"``).
REMOVED_TAIL = f" {TOMBSTONE_SUFFIX}"


def _kind(stamp: RevisionStamp, previous: RevisionStamp | None) -> str:
    if stamp.tombstone:
        return "removed"
    if stamp.revision == 1:
        return "created"
    return "restored" if previous is not None and previous.tombstone else "changed"


def _reason(stamp: RevisionStamp, names: Mapping[str, str]) -> str:
    reason = stamp.reason or ""
    return in_words(reason.removesuffix(REMOVED_TAIL) if stamp.tombstone else reason, names)


def session_changes(revisions: Iterable[RevisionStamp], names: Mapping[str, str]) -> list[SessionChange]:
    """The session's changes, newest first, their times on the athlete's zone, each id its reason cites
    in words (``names``, from ``cited.cited_names``)."""
    zone = athlete_zone()
    ordered = sorted(revisions, key=lambda r: r.revision)
    out = []
    for i, stamp in enumerate(ordered):
        local = stamp.issued.astimezone(zone)
        out.append(SessionChange(
            day=local.date(), time=local.strftime("%H:%M"), author=author_label(stamp.author),
            kind=_kind(stamp, ordered[i - 1] if i else None), reason=_reason(stamp, names),
        ))
    return out[::-1]
