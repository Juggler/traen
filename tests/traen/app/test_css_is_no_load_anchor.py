"""CSS is no load anchor (WORKLOG D146, E-S107): a swim's load is its full time times one rate.

CSS still classifies a swim, places a pace target and times a distance, so every tool keeps its
status. None of them may say the load rests on it: the declaration, the forecast, the audit and
the overview, each read as ``/mcp`` reads it. ``training_load``'s own line is pinned in
``test_reads_anchorless.py``.
"""

from __future__ import annotations

import pytest

from traen.analytics.forecast.projection import FORECAST_CSS_USE, forecast_anchor_uses
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.timezone import athlete_today

SUBJECT = "css-no-load@example.invalid"


@pytest.fixture
def declared():
    """An athlete with a current CSS, and the declaration's answer."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT), use_tool_caller("chat"):
        yield tools.declare_threshold("swim", "css", "1:40/100m", protocol="css_400_200")


def _css_use(anchors: list[dict]) -> str:
    (css,) = [row for row in anchors if row["anchor"] == "css"]
    return css["use"]


def test_a_css_declaration_promises_no_re_scored_load(declared):
    assert "re-classifies" in declared["applies_to"]
    assert "re-scores" not in declared["applies_to"]
    assert "No swim's load moves" in declared["applies_to"]


def test_the_forecast_and_the_audit_do_not_use_css_for_a_load(declared):
    with athlete_context(), open_session() as session:
        # with nothing planned the forecast states no anchor, so its one statement is read directly
        forecast = [row.model_dump(mode="json") for row in forecast_anchor_uses(session, athlete_today())]
    for use in (_css_use(forecast), _css_use(tools.plan_audit()["anchors"])):
        assert "flat rate on its minutes" in use
        assert "used for the load estimates" not in use and "load estimates and" not in use


@pytest.mark.parametrize("current", [True, False])
def test_the_css_use_says_what_css_times(current):
    use = FORECAST_CSS_USE[current]
    assert "flat rate on its minutes" in use
    if current:
        assert "check" in use and "distances" in use  # it also checks that stored minutes are whole
    else:
        assert "untimed" in use and "needs no CSS" not in use


def test_the_overview_does_not_say_the_load_uses_css(declared):
    body = str(tools.athlete_overview(sections=["thresholds", "scoring"]))
    assert "the sync uses it" in body  # it still classifies a swim
    assert "load uses it" not in body
    assert "speed/CSS" not in body and "rests and pauses included" in body
