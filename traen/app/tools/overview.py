"""The athlete overview as a tool — everything measured about the athlete in one bounded
read (the MCP pivot's ``athlete_overview``).

The athlete's own Claude starts every conversation knowing nothing; this is its opening
read. It renders ``traen.analytics.overview`` (``traen tool athlete_overview`` prints it) —
and adds nothing to it: measured data and what the system derives from it, never a
declared profile, a plan or the athlete's own words (the harness's
``overview-measured-only`` guard holds the package; this adapter only chooses the
sections and the budget). The whole brief runs 12–20k tokens, so the default is a subset
held to 16 000 characters, and every section is one call away.

The sections are named as the overview package names them (``build.SECTIONS``: the key
each section's heading is rendered under, in the brief's order), and the enum this tool
publishes is read off those names, so a section the brief gains is selectable the day it
is composed (the toolkit evaluation's item 11).

Read-only twice over: the tool is registered as a read, and its transaction is READ ONLY,
so a write anywhere beneath it fails loudly instead of landing.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from traen.analytics.overview.build import SECTION_NAMES
from traen.db.tenancy import athlete_context, current_subject

#: The opening read: what data there is, the anchors and zones everything is scaled by, the
#: long view, the last year week by week, and the last weeks day by day. The rest is one
#: call away; the every-session list alone is as long as this whole set. ``tests`` (all
#: threshold evidence on record, the test sessions, the HR maxima) left the set with WORKLOG
#: D203: the set keeps each anchor's one status today, and the history is read for a retest.
DEFAULT_SECTIONS: tuple[str, ...] = ("coverage", "thresholds", "yearly", "weekly", "daily")

#: The default set's budget, and a named selection's (one that holds the whole brief). The
#: default was 20,000 until ``tests`` left the set (WORKLOG D203); at 16,000 the set stays at
#: about the depth it had, rather than spending the freed room on more weeks and days.
DEFAULT_SET_MAX_CHARS = 16_000
NAMED_MAX_CHARS = 50_000

#: What ``sections`` takes: a section's name, or ``all`` for the whole brief.
SectionChoice = Literal[("all", *SECTION_NAMES)]


def chosen_sections(sections: list[str] | None) -> tuple[str, ...]:
    """The names a call renders, in the brief's order: the default set when none are named,
    every section for ``all``."""
    if not sections:
        return DEFAULT_SECTIONS
    if "all" in sections:
        return SECTION_NAMES
    return tuple(name for name in SECTION_NAMES if name in sections)


# The section names are listed in the description because the athlete's Claude has no other
# way to learn what each holds; the default set and its budget are what keep the opening
# read near 5k tokens instead of the whole brief's 12–20k.
def athlete_overview(
    sections: Annotated[
        list[SectionChoice] | None,
        Field(description="Section keys, or 'all' for the whole brief. Omit for the default set."),
    ] = None,
    max_chars: Annotated[
        int | None,
        Field(ge=2_000, le=50_000, description="Character budget. Default 16,000 for the default set, else 50,000."),
    ] = None,
) -> dict:
    """Everything measured about the athlete as one plain-text brief; fx_ columns: power and pace
    load on today's anchors. Read it before planning. Sections: coverage, thresholds
    (anchors, zone names), tests (threshold evidence, test sessions), yearly, scoring, monthly,
    weekly, intensity, performance (bests), wellness, key_sessions, daily, activities. Default:
    coverage, thresholds, yearly, weekly, daily."""
    from sqlalchemy import text

    from traen.analytics.overview.build import TRUNCATION_MARKER, fit, select
    from traen.analytics.overview.collect import collect
    from traen.analytics.overview.prepare import prepare
    from traen.db.session import open_session
    from traen.memo import analytics_memo, bounded_reads

    chosen = chosen_sections(sections)
    budget = max_chars or (DEFAULT_SET_MAX_CHARS if not sections else NAMED_MAX_CHARS)
    # One request memo: the brief runs the threshold pipeline five times (the targeting
    # read, the stale history, the served zones, the load anchors' two passes), and under
    # the memo they share one candidate read and one workout scan per sport.
    with athlete_context(), analytics_memo(), bounded_reads(), open_session() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        data = collect(session, subject=current_subject(), curves="performance" in chosen)
        _, brief = fit(data, prepare(data), budget, composers=select(chosen))

    payload: dict = {"sections": list(chosen), "chars": len(brief)}
    others = [name for name in SECTION_NAMES if name not in chosen]
    if others:
        payload["other_sections"] = others
    if brief.endswith(TRUNCATION_MARKER):
        payload["note"] = "cut at the character budget: ask for fewer sections or a larger max_chars"
    payload["text"] = brief
    return payload
