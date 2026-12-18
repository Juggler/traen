"""Assemble the athlete overview and fit it under the character budget."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

from traen.analytics.overview import sections_context as ctx
from traen.analytics.overview import sections_recent as recent
from traen.analytics.overview import sections_training as training
from traen.analytics.overview.collect import OverviewData
from traen.analytics.overview.models import DEPTH_LADDER, AthleteOverview, OverviewDepth, OverviewSection
from traen.analytics.overview.prepare import Prepared
from traen.refusal import Refused

#: The marker that closes an overview cut at the hard limit (the last resort).
TRUNCATION_MARKER = "\n[overview truncated at the character budget]\n"

Composer = Callable[[OverviewData, Prepared, OverviewDepth], OverviewSection]

#: Every section by its name, in the brief's order — the order a reader needs them: how
#: much data there is, the anchors everything is scaled by and the evidence behind them,
#: then the long view down to the last days. A section's name is the key its composer
#: renders the section under (``OverviewSection.key``): the brief's own name for that
#: heading, which does not change with the depth the budget sets (the heading's window
#: does). ``athlete_overview`` publishes these names and selects by them (:func:`select`).
SECTIONS: dict[str, Composer] = {
    "coverage": ctx.coverage,
    "thresholds": ctx.thresholds,
    "tests": ctx.evidence_and_tests,
    "yearly": training.yearly,
    "scoring": ctx.scoring_history,
    "monthly": training.monthly,
    "weekly": training.weekly,
    "intensity": training.intensity,
    "performance": training.performance,
    "wellness": training.wellness_monthly,
    "key_sessions": recent.key_sessions,
    "daily": recent.daily,
    "activities": recent.recent_activities,
}
SECTION_NAMES: tuple[str, ...] = tuple(SECTIONS)
COMPOSERS: tuple[Composer, ...] = tuple(SECTIONS.values())


def select(names: Iterable[str]) -> tuple[Composer, ...]:
    """The composers of the named sections, in the brief's order, whatever order they were
    named in; an unknown name is refused, naming the sections."""
    wanted = set(names)
    unknown = sorted(wanted - SECTIONS.keys())
    if unknown:
        raise Refused(f"unknown overview section {unknown[0]!r}; the sections are {', '.join(SECTION_NAMES)}")
    return tuple(composer for name, composer in SECTIONS.items() if name in wanted)


def compose(
    data: OverviewData,
    prep: Prepared,
    depth: OverviewDepth,
    *,
    composers: Sequence[Composer] = COMPOSERS,
) -> AthleteOverview:
    return AthleteOverview(
        header=ctx.header(data),
        sections=[composer(data, prep, depth) for composer in composers],
        depth=depth,
    )


def fit(
    data: OverviewData,
    prep: Prepared,
    max_chars: int,
    *,
    composers: Sequence[Composer] = COMPOSERS,
) -> tuple[AthleteOverview, str]:
    """The deepest rung of the depth ladder whose rendering fits ``max_chars``.

    When even the shallowest rung is too long, its rendering is cut at the budget
    and closed with :data:`TRUNCATION_MARKER` — the budget is a hard guarantee.
    ``composers`` selects the sections (``athlete_overview`` passes the chosen ones).
    """
    overview: AthleteOverview | None = None
    text = ""
    for depth in DEPTH_LADDER:
        overview = compose(data, prep, depth, composers=composers)
        text = overview.render()
        if len(text) <= max_chars:
            return overview, text
    assert overview is not None
    keep = max(0, max_chars - len(TRUNCATION_MARKER))
    return overview, text[:keep] + TRUNCATION_MARKER
