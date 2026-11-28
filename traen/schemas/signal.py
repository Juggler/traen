"""What activity matching returns (``traen.transformers.matching.match_session``)."""

from pydantic import BaseModel, ConfigDict


class SessionMatch(BaseModel):
    """The planned session an activity matched.

    ``session_id`` is the matched session's ``s_`` id (``traen.plan.match_source``),
    opaque to the matcher and echoed straight back; None when no session matched.
    """

    model_config = ConfigDict(frozen=True)

    session_id: str | None
