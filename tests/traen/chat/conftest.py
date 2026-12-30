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
from traen.chat import tools as tools_module
from traen.chat.runtime import ChatRuntime
from traen.chat.tools import CoachTools, ToolOutcome
from traen.config import get_settings
from traen.db.tenancy import provision_user
from traen.notifications import dispatch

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
    """The clock of the runtime and of the chat's own tools, set by the test."""
    state = {"now": dt.datetime.now(dt.timezone.utc)}
    for module in (runtime_module, tools_module):
        monkeypatch.setattr(module, "_now", lambda: state["now"])
    return state


@pytest.fixture
def pushes(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(runtime_module, "notify_later", lambda _athlete, _producer, turn_id: sent.append(turn_id))
    return sent


@pytest.fixture
def handed(monkeypatch):
    """The pushes that reach the push worker, by producer; every call of a tool is a plan write that pushes, as the
    published tools make it."""
    sent: list[str] = []
    monkeypatch.setattr(dispatch.webpush, "is_configured", lambda _settings: True)
    monkeypatch.setattr(dispatch, "_push_worker", lambda: type("W", (), {
        "submit": staticmethod(lambda _run, _deliver, _athlete, producer, *_: sent.append(producer.__name__))})())

    async def writes(self, name, arguments):
        dispatch.notify_later(self.athlete_id, dispatch.notify_plan_items_change, "w1")
        return ToolOutcome(text="{}")

    monkeypatch.setattr(CoachTools, "call", writes)
    return sent
