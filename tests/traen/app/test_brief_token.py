"""The brief token (``traen.app.mcp.brief_token``): signed for one athlete and stamp, current for a day.

A token this server signed for this athlete within 24 hours yields its stamp. Anything else is
refused with one of two codes and a message that names the repair and never quotes the token: none
sent (``NO_BRIEF``); one sent and no good (``STALE_BRIEF``, P4 A.2), whether older than a day, not
signed here, signed under another key or for another athlete, or tampered, and all of those but the
first in the same words. The key is derived under its own label, so neither an OAuth token nor a
token signed from another secret is accepted.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine
from itsdangerous import URLSafeTimedSerializer

from traen.app.mcp import brief_token
from traen.app.mcp.brief_token import MAX_AGE_S, BriefTokenRefused, sign, stamp_of

A, B = uuid.UUID(int=1), uuid.UUID(int=2)
CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)


def _refused(token, athlete=A) -> BriefTokenRefused:
    with pytest.raises(BriefTokenRefused) as caught:
        stamp_of(token, athlete)
    assert "plan_brief()" in caught.value.message and caught.value.message.endswith("Nothing was written.")
    if token:
        assert token not in caught.value.message
    return caught.value


def test_a_token_yields_its_stamp_for_its_athlete_within_a_day():
    with time_machine.travel(CLOCK, tick=False):
        token = sign(A, 7)
    with time_machine.travel(CLOCK + dt.timedelta(seconds=MAX_AGE_S), tick=False):
        assert stamp_of(token, A) == 7
        assert stamp_of(token, str(A)) == 7


def test_absent_is_no_brief_and_forged_tampered_or_another_athletes_is_stale():
    with time_machine.travel(CLOCK, tick=False):
        token = sign(A, 7)
        assert _refused(None).code == "NO_BRIEF"
        assert _refused("").code == "NO_BRIEF"
        assert _refused("not-a-token").code == "STALE_BRIEF"
        assert _refused(token, B).code == "STALE_BRIEF"
        # payload.timestamp.signature (the payload may itself start with a "." when compressed)
        _, issued, signature = token.rsplit(".", 2)
        forged = f"{sign(B, 7).rsplit('.', 2)[0]}.{issued}.{signature}"  # B's payload under A's signature
        assert _refused(forged).code == "STALE_BRIEF"
        assert _refused(token[:-2] + ("AA" if not token.endswith("AA") else "BB")).code == "STALE_BRIEF"


def test_a_token_signed_under_another_key_or_label_is_stale():
    with time_machine.travel(CLOCK, tick=False):
        other_secret = URLSafeTimedSerializer(
            brief_token._derived_key("another secret"), salt="traen-mcp-brief").dumps({"a": str(A), "s": 7})
        raw_secret = URLSafeTimedSerializer("dev-secret", salt="traen-mcp-brief").dumps({"a": str(A), "s": 7})
        oauth_label = URLSafeTimedSerializer(
            brief_token._derived_key("x"), salt="traen-mcp-access").dumps({"a": str(A), "s": 7})
        for token in (other_secret, raw_secret, oauth_label):
            assert _refused(token).code == "STALE_BRIEF"


def test_the_brief_key_is_not_the_oauth_key():
    from traen.app.mcp import oauth

    assert brief_token._derived_key("s") != oauth._derived_key("s")


def test_a_payload_without_a_whole_stamp_is_stale():
    with time_machine.travel(CLOCK, tick=False):
        serializer = brief_token._serializer()
        for payload in ({"a": str(A)}, {"a": str(A), "s": "7"}, {"a": str(A), "s": True}, {"a": str(A), "s": -1},
                        {"s": 7}, [str(A), 7]):
            assert _refused(serializer.dumps(payload)).code == "STALE_BRIEF"


def test_a_day_and_a_second_old_is_stale_and_so_is_one_from_the_future():
    with time_machine.travel(CLOCK, tick=False):
        token = sign(A, 7)
    with time_machine.travel(CLOCK + dt.timedelta(seconds=MAX_AGE_S + 1), tick=False):
        assert _refused(token).code == "STALE_BRIEF"
        assert _refused(token, B).message == _refused("not-a-token").message  # never merely old
    with time_machine.travel(CLOCK - dt.timedelta(hours=1), tick=False):
        assert _refused(token).code == "STALE_BRIEF"
    # The tolerance for a clock behind the issuer's is 300 s: 299 s early is read, 301 s is not.
    with time_machine.travel(CLOCK - dt.timedelta(seconds=299), tick=False):
        assert stamp_of(token, A) == 7
    with time_machine.travel(CLOCK - dt.timedelta(seconds=301), tick=False):
        assert _refused(token).code == "STALE_BRIEF"


def test_another_athletes_token_reads_as_a_forged_one():
    with time_machine.travel(CLOCK, tick=False):
        token = sign(A, 7)
        assert _refused(token, B).message == _refused("not-a-token").message
