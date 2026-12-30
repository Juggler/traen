"""The coach's assessment on a done session's page, in a real browser: it stands under the purpose with the facts of
the key part behind a fold, on a phone and on a desktop, and a note the athlete adds shows as news since it was written.

The gallery's invented athlete; the assessment is written by the item write the coach's tool runs, the ride's three
efforts as the detector would store them."""

from __future__ import annotations

import re

import pytest
import yaml
from playwright.sync_api import expect
from sqlalchemy import select

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import OVERFLOW, TIMEOUT, UNNAMED, sign_in
from traen.analytics import plan_measures as pm
from traen.coach.items.write import put_items
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user
from traen.interactions.store import add_comment
from traen.schemas.plan_items import ItemPut

WHY = "The first two efforts sat on target; the third fell away although the legs felt fresh."


def seed_judged_ride() -> None:
    """The gallery's sweet-spot ride with its efforts found, the last one faded, and its coach's word on it."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, history=False)
    bouts = [{"order": n + 1, "start_sec": 600 + n * 900, "end_sec": 1200 + n * 900, "duration_sec": 600,
              "avg_power": watts, "avg_hr": 156 + n, "end_hr": 160 + 2 * n}
             for n, watts in enumerate((247.0, 245.0, 226.0))]
    with use_athlete(provision_user(SMOKE_EMAIL)), open_session() as s:
        ride = s.execute(select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
                         .where(RawActivity.provider_activity_id == seed.RIDE_KEY)).scalar_one()
        ride.interval_analysis = {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": []}]}
        s.commit()
    content = {"kind": "assessment", "status": "written", "session": seed.DONE_RIDE, "outcome": "partly",
               "next": "repeat", "why": WHY, "next_note": "The same three efforts, after an easier day."}
    with use_athlete(provision_user(SMOKE_EMAIL)):
        put_items(get_engine(), [ItemPut(item_yaml=yaml.safe_dump(content), base_revision="new")],
                  reason="the week's key ride", author="mcp", stamp_measures=pm.stamp, print_measure=pm.print_measure)


@pytest.mark.parametrize("width", [390, 1440])
def test_the_assessment_stands_under_the_purpose_with_the_facts_behind_a_fold(page_factory, dashboard_url, width):
    seed_judged_ride()
    page = page_factory(viewport={"width": width, "height": 844})
    sign_in(page, dashboard_url, f"#/session/{seed.DONE_RIDE}")
    section = page.get_by_role("region", name="Purpose")
    expect(section.get_by_text("Partly achieved", exact=True)).to_be_visible(timeout=TIMEOUT)
    expect(section.get_by_text("3 of 3 planned reps found")).to_be_hidden()
    section.get_by_role("button", name="The key part in figures").click()
    expect(section.get_by_text("3 of 3 planned reps found")).to_be_visible()
    said = section.inner_text()
    order = [said.index(words) for words in (WHY, "Next time: Repeat.", "Work", "3 of 3 planned reps found")]
    assert order == sorted(order), said
    assert page.evaluate(OVERFLOW) <= 0 and page.evaluate(UNNAMED) == []


def test_a_note_added_after_it_shows_as_news(page_factory, dashboard_url):
    seed_judged_ride()
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, f"#/session/{seed.DONE_RIDE}")
    section = page.get_by_role("region", name="Purpose")
    expect(section.get_by_text("Partly achieved", exact=True)).to_be_visible(timeout=TIMEOUT)
    expect(section.get_by_text(re.compile("New since then"))).to_have_count(0)
    with use_athlete(provision_user(SMOKE_EMAIL)), open_session() as s:
        add_comment(s, seed.DONE_RIDE, "made-up words")
        s.commit()
    page.reload()
    expect(section.get_by_text(re.compile("New since then: a comment"))).to_be_visible(timeout=TIMEOUT)
