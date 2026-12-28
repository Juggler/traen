"""Shared fixtures for the coach chat's tests: a signed-in athlete, a runtime over a fake Anthropic client.

The chat runs in the server, fail-closed (``tests/traen/conftest.py``), so every test here does too, and its own
reads name their athlete with ``use_athlete``. PubMed is never reached: its definitions are stubbed to none.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.chat.fakes import FakeAnthropic
from traen.chat import pubmed
from traen.chat import runtime as runtime_module
from traen.chat.runtime import ChatRuntime
from traen.config import get_settings
from traen.db.tenancy import provision_user

SUBJECT = "coach-chat@example.com"


@pytest.fixture
def no_pubmed(monkeypatch):
    async def none(_url, *, client=None):
        return []

    monkeypatch.setattr(pubmed, "definitions", none)


@pytest.fixture
def athlete(no_pubmed):
    return provision_user(SUBJECT)


@pytest.fixture
def fake():
    return FakeAnthropic()


@pytest.fixture
def make_runtime(fake):
    def build(**overrides) -> ChatRuntime:
        settings = get_settings().model_copy(update={"coach_sweep": False, **overrides})
        return ChatRuntime(settings=settings, client=fake)

    return build


@pytest.fixture
def clock(monkeypatch):
    """The runtime's clock, set by the test."""
    state = {"now": dt.datetime.now(dt.timezone.utc)}
    monkeypatch.setattr(runtime_module, "_now", lambda: state["now"])
    return state


@pytest.fixture
def pushes(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(runtime_module, "notify_later", lambda _athlete, _producer, turn_id: sent.append(turn_id))
    return sent
