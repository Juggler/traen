"""The token relay (WORKLOG D290): traen asks the athlete's Google Apps Script web app for Garmin's
token, following its one redirect to Google's answer host only, and asks Garmin directly when the
relay itself fails. No network: every answer is an ``httpx.MockTransport``."""

from __future__ import annotations

import base64
import datetime as dt
import json
import re
from pathlib import Path

import httpx
import pytest

from traen.garmin import personal_api
from traen.garmin.personal_api import KeyRefused, PersonalApiError, RelayError, RelayNotPublic

_RELAY = "https://script.google.com/macros/s/AKfycbInventedDeployment123/exec"
_ANSWER = "https://script.googleusercontent.com/macros/echo?user_content_key=invented&lib=x"
_JWT = "aaa.bbb.ccc"
_SCRIPT = Path(__file__).resolve().parents[3] / "web" / "src" / "lib" / "garmin-token-relay.gs"


def _relay(answer: httpx.Response | None = None, *, location: str = _ANSWER, direct=None, seen=None):
    """A mock relay (a 302 from ``/exec`` to ``location``, then ``answer``) beside a mock Garmin
    token endpoint answering ``direct``."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if str(request.url) == _RELAY:
            assert request.method == "POST" and json.loads(request.content) == {"key": "the-key"}
            if location is None:  # /exec answers itself, as it does to a caller Google wants signed in
                return answer
            return httpx.Response(302, headers={"location": location})
        if request.url.host == "script.googleusercontent.com":
            assert request.method == "GET"
            return answer
        if request.url.path == personal_api.TOKEN_PATH:
            assert request.headers["Authorization"] == "ApiKey the-key"
            return direct if direct is not None else httpx.Response(500)
        raise AssertionError(f"unexpected request to {request.url.host}")

    return httpx.Client(base_url=personal_api.BASE_URL, transport=httpx.MockTransport(handler))


def _said(status: int, **more) -> httpx.Response:
    return httpx.Response(200, json={"relay": personal_api.RELAY_NAME, "status": status, **more})


def test_the_relay_hands_back_garmins_token():
    seen: list = []
    with _relay(_said(200, token=f" {_JWT}\n"), seen=seen) as http:
        assert personal_api.exchange_token_via_relay("the-key", _RELAY, http=http) == _JWT
    assert [r.url.host for r in seen] == ["script.google.com", "script.googleusercontent.com"]
    assert "the-key" not in str(seen[1].url)


@pytest.mark.parametrize(
    ("answer", "location", "error"),
    [
        (None, "https://accounts.google.com/ServiceLogin?continue=x", RelayNotPublic),  # deployed for its owner only
        (None, "https://example.com/macros/echo", RelayError),
        (None, "http://script.googleusercontent.com/macros/echo", RelayError),
        (None, "https://[::1]@script.googleusercontent.com/macros/echo", RelayError),  # unreadable to urlsplit
        (httpx.Response(200, text="<html>Sign in</html>"), _ANSWER, RelayError),
        (httpx.Response(200, json={"status": 200, "token": _JWT}), _ANSWER, RelayError),  # not traen's script
        (httpx.Response(404, text="the-key"), _ANSWER, RelayError),
        (httpx.Response(401, text="Unauthorized"), None, RelayNotPublic),  # for signed-in users only (12-17)
        (httpx.Response(403, text="Forbidden"), None, RelayNotPublic),
        (_said(401), _ANSWER, KeyRefused),
        (_said(500), _ANSWER, PersonalApiError),
        (_said(200, token="<html>the-key</html>"), _ANSWER, PersonalApiError),
    ],
)
def test_a_relay_that_fails_or_relays_a_failure_raises_without_quoting(answer, location, error):
    with _relay(answer, location=location) as http, pytest.raises(error) as caught:
        personal_api.exchange_token_via_relay("the-key", _RELAY, http=http)
    assert type(caught.value) is error and "the-key" not in str(caught.value)


def test_an_address_that_is_not_an_apps_script_web_app_is_never_asked():
    with _relay(direct=httpx.Response(200, text=_JWT)) as http, pytest.raises(RelayError):
        personal_api.exchange_token_via_relay("the-key", "https://example.com/macros/s/AKfycbInvented/exec", http=http)


@pytest.mark.parametrize(
    ("url", "matches"),
    [
        (_RELAY, True),
        ("https://script.google.com/a/macros/example.org/s/AKfycbInventedDeployment123/exec", True),
        ("https://script.google.com/macros/s/AKfycbInventedDeployment123/dev", False),
        ("https://script.google.com.example.com/macros/s/AKfycbInventedDeployment123/exec", False),
        ("https://script.google.com/macros/s/AKfycbInventedDeployment123/exec?x=1", False),
        ("https://script.google.com/macros/s/../exec", False),
    ],
)
def test_the_address_pattern(url, matches):
    assert bool(personal_api.RELAY_URL_PATTERN.match(url)) is matches


def test_a_failed_relay_falls_back_to_garmin_directly():
    with _relay(httpx.Response(200, text="<html>Sign in</html>"), direct=httpx.Response(200, text=_JWT)) as http:
        assert personal_api.obtain_token("the-key", relay_url=_RELAY, http=http) == _JWT


def test_a_key_refused_through_the_relay_is_not_asked_again():
    seen: list = []
    with _relay(_said(401), direct=httpx.Response(200, text=_JWT), seen=seen) as http, pytest.raises(KeyRefused):
        personal_api.obtain_token("the-key", relay_url=_RELAY, http=http)
    assert all(r.url.path != personal_api.TOKEN_PATH for r in seen)


def test_when_both_routes_fail_the_error_names_both():
    with _relay(httpx.Response(503), direct=httpx.Response(500)) as http, pytest.raises(PersonalApiError) as caught:
        personal_api.obtain_token("the-key", relay_url=_RELAY, http=http)
    assert not isinstance(caught.value, RelayError)
    assert "relay answered 503" in str(caught.value) and "directly, Garmin's token endpoint answered 500" in str(
        caught.value
    )


def test_a_client_given_a_token_asks_for_none():
    seen: list = []
    with _relay(seen=seen) as http:
        client = personal_api.PersonalApiClient("the-key", http=http, token=_JWT, relay_url=_RELAY)
    assert client.token == _JWT and seen == []


def test_a_tokens_end_is_read_from_its_exp_claim():
    claims = base64.urlsafe_b64encode(json.dumps({"exp": 1797152400}).encode()).decode().rstrip("=")
    assert personal_api.token_expires_at(f"eyJ.{claims}.sig") == dt.datetime(2026, 12, 13, 9, 0, tzinfo=dt.UTC)
    huge = base64.urlsafe_b64encode(json.dumps({"exp": 10**18}).encode()).decode().rstrip("=")
    listed = base64.urlsafe_b64encode(b"[1]").decode()
    for unreadable in ("aaa.bbb.ccc", "no-dots", "a.e30.c", f"a.{listed}.c", f"a.{huge}.c"):
        assert personal_api.token_expires_at(unreadable) is None


def test_the_script_the_card_hands_over_asks_garmins_token_url_and_names_itself():
    """The Apps Script is copied by hand into the athlete's Google account: it must ask the URL the
    direct exchange asks and answer with the name traen checks."""
    script = _SCRIPT.read_text(encoding="utf-8")
    assert re.search(r'TOKEN_URL\s*=\s*"([^"]+)"', script).group(1) == personal_api.BASE_URL + personal_api.TOKEN_PATH
    assert re.search(r'RELAY\s*=\s*"([^"]+)"', script).group(1) == personal_api.RELAY_NAME
