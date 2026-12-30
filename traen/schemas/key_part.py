"""What was measured of the key part of one completed session: the facts a coach judges its stimulus on.

A boundary schema: ``week_review(detail=true)``, ``activity_detail``, the session page and the stamp of an
``assessment`` plan item all carry this one shape, built once by :mod:`traen.analytics.key_part`, so no two
surfaces can word or count a session differently. Facts only. No published rule turns them into "the
session did its work" (E-S314), so no field here says so: the coach's assessment does
(``traen.schemas.plan_items``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

#: How the key part is known (E-S314; the levels are traen's own convention).
#:
#: - ``measured``: recorded, and every rep, or the steady work, read on its target's own metric.
#: - ``partly_measured``: recorded, and some of it not read so.
#: - ``logged``: the athlete's own log, part by part: strength sets, or a swim with its times.
#: - ``reported``: the athlete's words about it, and no recording.
#: - ``none``: a tick, or a rating or feel alone. Nobody can say from it what the key part was like.
Evidence = Literal["measured", "partly_measured", "logged", "reported", "none"]


class KeyPartFacts(BaseModel):
    """The key part of a completed session, warm-up and cool-down left out, in sentences.

    Each list holds finished sentences with their units: what a coach reads and a screen prints. A field
    with nothing to say is empty, and why it is empty stands in ``not_observed``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: Evidence = Field(description="How the key part is known.")
    work: list[str] = Field(default_factory=list, description="What was done of the planned work.")
    held: list[str] = Field(default_factory=list, description="How the output held from early to late.")
    recoveries: str | None = Field(default=None, description="The recoveries taken beside those prescribed.")
    strength: list[str] = Field(default_factory=list, description="The strength sets, load and reps left.")
    effort: list[str] = Field(default_factory=list, description="What the athlete said of the effort.")
    not_observed: list[str] = Field(default_factory=list, description="What nobody measured or said.")

    def view(self) -> dict:
        """The facts as every read serves them and an assessment's stamp keeps them: an empty field left out."""
        return {name: value for name, value in self.model_dump(mode="json").items() if value}
