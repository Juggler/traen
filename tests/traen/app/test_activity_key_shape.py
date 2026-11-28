"""One activity-key shape, refused the same way by every route and tool that takes a key.

``/api/activity/{key}`` once passed its key unread to the page build, so a NUL byte reached
Postgres (which refuses one in text) and the route answered 500 instead of the 400 its
sibling routes gave. The shape lives once, ``traen.schemas.activity_detail.is_activity_key``;
a new ``{key}`` or ``{activity_key}`` route fails ``test_every_activity_key_route_is_listed``
until it joins ``REQUESTS``, and is then held to the same refusals.

The tools had the same hole: a NUL byte in a tool call's ``activity_key`` reached Postgres
and came back as a database error. A tool refuses a malformed key the way it refuses an
unknown one, and a new tool parameter naming an activity key fails
``test_every_activity_key_tool_parameter_is_listed`` until it joins ``TOOL_CALLS``.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from urllib.parse import quote

import pytest
import time_machine
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from tests.traen import session_analysis_fixtures as fx
from traen.app import tools
from traen.app.server import build_app
from traen.app.surface import use_tool_caller
from traen.db.tenancy import provision_user, use_subject
from traen.interactions.session_report import SessionReportError
from traen.plan.session_read import CoachReadError
from traen.schemas.activity_detail import is_activity_key
from traen.sync.manual import ManualLogError

#: Keys no activity can have, each with the reason it is here.
REFUSED: tuple[str, ...] = (
    "21000000301\x00",  # a NUL byte, which Postgres refuses in text
    "21000 301",        # a space
    "man_abc\n",        # a trailing newline, which a `$` anchor lets through
    "a" * 256,          # longer than the column
    "",                 # nothing
)

#: Every route whose path takes an activity key, with a body its handler accepts, so the
#: request reaches the gate (an invalid body is answered 422 before the handler runs).
REQUESTS: dict[tuple[str, str], dict | None] = {
    ("GET", "/api/activity/{key}"): None,
    ("GET", "/api/activities/{activity_key}/report"): None,
    ("PUT", "/api/activities/{activity_key}/report"): {},
    ("PUT", "/api/activities/{activity_key}/shoe"): {"shoe_id": None},
}


def test_the_shape_admits_a_garmin_and_a_manual_key():
    assert is_activity_key("21000000301") and is_activity_key("man_0123abcd4567")
    assert not any(is_activity_key(key) for key in REFUSED)


@pytest.fixture
def client(monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with TestClient(build_app(), raise_server_exceptions=False) as c:
        yield c


def test_every_activity_key_route_is_listed(client):
    routes = {
        (method, ctx.path)
        for ctx in iter_route_contexts(client.app.routes)
        if ctx.path and ("{key}" in ctx.path or "{activity_key}" in ctx.path) and ctx.path.startswith("/api/")
        for method in ctx.methods or ()
    }
    assert routes == set(REQUESTS), "a route that takes an activity key must be listed in REQUESTS"


@pytest.mark.parametrize(("method", "path"), sorted(REQUESTS))
def test_every_activity_key_route_refuses_another_shape_with_400(client, method, path):
    for key in REFUSED[:-1]:  # an empty segment is another route (or none), never this one
        url = path.replace("{key}", quote(key, safe="")).replace("{activity_key}", quote(key, safe=""))
        answer = client.request(method, url, json=REQUESTS[(method, path)])
        assert answer.status_code == 400, (key, answer.status_code, answer.text)
        assert answer.json() == {"detail": "invalid activity key"}


#: Keys shaped like no activity's, each built on a real one so only the shape is wrong.
MALFORMED_KEYS: tuple[str, ...] = (
    f"{fx.KEY}\x00",               # a NUL byte, which Postgres refuses in text
    f"{fx.KEY[:5]}\x00{fx.KEY[5:]}",
    f"{fx.KEY[:5]} {fx.KEY[5:]}",   # a space inside
    fx.KEY * 26,                    # longer than the column
)

#: Every tool parameter that names an activity key: the call with ``key`` in that place, and
#: the refusal the tool gives a key it does not know.
TOOL_CALLS: dict[tuple[str, str], tuple[Callable[[str], object], type[Exception]]] = {
    ("activity_detail", "activity_key"): (lambda key: tools.activity_detail(key), CoachReadError),
    ("test_review", "activity_key"): (lambda key: tools.test_review(key, "ftp_20min"), CoachReadError),
    ("test_review", "activity_keys"): (
        lambda key: tools.test_review(None, "cp_multi_trial", activity_keys=[key]), CoachReadError,
    ),
    ("declare_threshold", "activity_key"): (
        lambda key: tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min", activity_key=key),
        ValueError,
    ),
    ("declare_threshold", "activity_keys"): (
        lambda key: tools.declare_threshold(
            "bike", "critical_power", 280, protocol="cp_multi_trial", activity_keys=[key],
        ),
        ValueError,
    ),
    ("session_context", "activity_key"): (lambda key: tools.session_context(key), CoachReadError),
    ("session_structure", "activity_key"): (lambda key: tools.session_structure(key), CoachReadError),
    ("session_stats", "activity_key"): (
        lambda key: tools.session_stats(key, ["rep:1"], ["power"], ["mean"]), CoachReadError,
    ),
    ("session_series", "activity_key"): (
        lambda key: tools.session_series(key, ["power"], ["rep:1"]), CoachReadError,
    ),
    ("session_kinetics", "activity_key"): (
        lambda key: tools.session_kinetics(key, "rep:1", "hr"), CoachReadError,
    ),
    ("session_compare", "activity_key"): (
        lambda key: tools.session_compare(key, "rep:1", "rep:2", ["power"], ["mean"]), CoachReadError,
    ),
    ("session_compare", "b_activity_key"): (
        lambda key: tools.session_compare(fx.KEY, "rep:1", "rep:2", ["power"], ["mean"], b_activity_key=key),
        CoachReadError,
    ),
    ("session_history", "activity_key"): (lambda key: tools.session_history(activity_key=key), CoachReadError),
    ("record_session_report", "activity_key"): (
        lambda key: tools.record_session_report(key, {"session_rpe": 6}), SessionReportError,
    ),
    ("delete_logged_activity", "activity_key"): (
        lambda key: tools.delete_logged_activity(key), ManualLogError,
    ),
}


def test_every_activity_key_tool_parameter_is_listed():
    named = {
        (tool.__name__, name)
        for tool in [*tools.ALL_TOOLS, *tools.OPTIONAL_TOOLS]
        for name in inspect.signature(tool).parameters
        if "activity_key" in name
    }
    assert named == set(TOOL_CALLS), "a tool parameter that names an activity must be listed in TOOL_CALLS"


@pytest.fixture
def ride():
    """The 5 x 5 ride under its key, so a malformed key differs from a real one in shape alone."""
    with time_machine.travel(fx.CLOCK, tick=False):
        fx.seed_five_by_five()
        with use_subject(fx.SUBJECT), use_tool_caller("chat"):
            yield


@pytest.mark.parametrize(("tool", "parameter"), sorted(TOOL_CALLS))
def test_every_activity_key_tool_refuses_a_malformed_key_as_unknown(ride, tool, parameter):
    call, refusal = TOOL_CALLS[(tool, parameter)]
    for key in MALFORMED_KEYS:
        with pytest.raises(refusal) as refused:
            call(key)
        assert repr(key) in str(refused.value), (key, str(refused.value))
