"""The last change of what is the athlete's own in a goal or in an entry of their week, as their Profile shows it."""

from __future__ import annotations

from collections.abc import Iterable

from traen.pages.dashboard._text import author_label
from traen.plan.own_changes import OwnChange
from traen.schemas.dashboard import OwnTouch, OwnWas
from traen.timezone import athlete_day


def own_touch(change: OwnChange, was: Iterable[tuple[str, str | None]], *, undo: bool) -> OwnTouch:
    """Who made ``change`` and when, what each field it changed ``was``, and whether it can be taken back."""
    return OwnTouch(by=author_label(change.author), on=athlete_day(change.ts), added=change.before is None,
                    was=[OwnWas(label=called.capitalize(), text=text) for called, text in was], undo=undo)
