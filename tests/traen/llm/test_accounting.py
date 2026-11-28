"""The LLM cost-accounting chokepoint: the bounded call, priced and recorded.

``tracked_message`` is driven with stub clients (no tokens spent); ledger rows are read
back under the athlete's RLS scope.
"""

from __future__ import annotations

from types import SimpleNamespace

import anyio
import pytest
from pydantic import BaseModel
from sqlalchemy import select

from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.llm import accounting
from traen.llm.events import TokenUsage


def _rows(athlete_id) -> list[LLMCostEvent]:
    with use_athlete(athlete_id), open_session() as s:
        rows = s.execute(select(LLMCostEvent).order_by(LLMCostEvent.model)).scalars().all()
        s.expunge_all()
        return rows


# ── pricing one request ──────────────────────────────────────────────────────


def test_no_usage_yields_no_events():
    assert accounting.cost_events_from_usage(
        consumer="swim:parse", provider="meta", model="muse-spark-1.3-contributor", usage=None,
    ) == []


def test_a_provider_that_reports_no_money_gets_a_computed_cost():
    """Tokens in, USD out of the rate card, and the row says which table priced it so the
    number can be reproduced later."""
    (e,) = accounting.cost_events_from_usage(
        consumer="swim:parse", provider="openai", model="gpt-5.6-terra",
        # Under the 272k boundary, so the standard tier applies — a million here would
        # silently be priced at the high tier and assert the wrong number.
        usage=TokenUsage(input_tokens=100_000, output_tokens=0),
    )
    assert e.cost_source == "computed"
    assert e.cost_usd == pytest.approx(100_000 * 2.00 / 1e6)
    assert e.pricing_revision  # stamped, so a re-price can reproduce it


def test_a_model_with_no_rate_card_records_unknown_rather_than_a_guess():
    """The load-bearing invariant: an unpriced row keeps its tokens, so it becomes
    pricable the day a card exists — whereas a guessed number would be indistinguishable
    from a real one forever after."""
    (e,) = accounting.cost_events_from_usage(
        consumer="swim:parse", provider="anthropic", model="claude-model-with-no-card",
        usage=TokenUsage(input_tokens=100, output_tokens=20),
    )
    assert e.cost_source == "unknown" and e.cost_usd is None
    assert e.input_tokens == 100  # the tokens are kept, so the row is re-pricable


def test_a_request_over_the_floor_gets_the_high_tier():
    """A price tier is a per-request threshold, and a bounded call is one request."""
    (e,) = accounting.cost_events_from_usage(
        consumer="swim:parse", provider="openai", model="gpt-5.6-terra",
        usage=TokenUsage(input_tokens=300_000, output_tokens=1_000),
    )
    assert e.cost_usd == pytest.approx((300_000 * 4.00 + 1_000 * 18.00) / 1e6)


def test_a_single_tier_card_prices_every_bucket():
    (e,) = accounting.cost_events_from_usage(
        consumer="swim:parse", provider="anthropic", model="claude-opus-5",
        usage=TokenUsage(input_tokens=17, output_tokens=13_309, cache_read_tokens=462_208, cache_write_tokens=66_298),
    )
    assert e.cost_usd == pytest.approx(
        (17 * 5.00 + 462_208 * 0.50 + 66_298 * 6.25 + 13_309 * 25.00) / 1e6
    )


def test_ledger_rows_are_athlete_scoped():
    """RLS: one athlete's spend is invisible under another athlete's scope."""
    a_alice = provision_user("alice@example.com")
    a_bob = provision_user("bob@example.com")
    accounting.record_cost_events(
        subject="alice@example.com",
        events=accounting.cost_events_from_usage(
            consumer="swim:parse", provider="meta", model="muse-spark-1.3-contributor",
            usage=TokenUsage(input_tokens=10, output_tokens=5),
        ),
    )
    assert len(_rows(a_alice)) == 1
    assert _rows(a_bob) == []


# ── tracked_message ──────────────────────────────────────────────────────────


class _Out(BaseModel):
    """A real Pydantic class, because StructuredSpec.output_format demands one — the
    SDKs derive their schema from the class, so a stand-in would not be exercising
    the same contract."""

    value: str = ""


class _StubResponse:
    usage = SimpleNamespace(input_tokens=100, output_tokens=20)
    model = "claude-haiku-4-5"
    parsed_output = None


class _StubClient:
    def __init__(self):
        self.messages = SimpleNamespace(parse=self._parse)
        self.calls: list[dict] = []

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return _StubResponse()


def test_tracked_message_disables_thinking(monkeypatch):
    """An extraction has nothing to reason about — the grammar already fixes the
    shape — and the model default is not a stable thing to lean on: Haiku 4.5
    does not think unless given a budget, Sonnet 5 thinks whenever the parameter
    is unset. Left implicit, the same call cost 430 output tokens per sample on
    one tier and 2 231 on the other, and truncated two parses that spent their
    `max_tokens` thinking before finishing the object."""
    monkeypatch.setattr(accounting, "record_cost_events", lambda **_: None)
    client = _StubClient()

    async def _call():
        return await accounting.tracked_message(
            consumer="swim:parse", subject="luka@example.com",
            model_ref="anthropic:claude-sonnet-5", effort="none", system="s", prompt="p",
            output_format=_Out, max_tokens=100, client=client,
        )

    anyio.run(_call)
    assert client.calls[0]["thinking"] == {"type": "disabled"}


def test_tracked_message_returns_when_the_ledger_write_blocks(monkeypatch):
    """A stuck Postgres must cost an accounting row, never the athlete's result.

    `try/except` cannot deliver that: an unreachable or lock-contended database
    does not raise, it BLOCKS. The assertion is on the CALLER returning — the
    bound is only real if the cancel scope declines to join the stuck thread,
    so dropping `abandon_on_cancel` fails this test rather than merely making
    it slower.
    """
    import threading
    import time

    released = threading.Event()
    entered = threading.Event()

    def _hangs(*, subject, events):
        entered.set()
        released.wait(timeout=30)

    monkeypatch.setattr(accounting, "record_cost_events", _hangs)
    monkeypatch.setattr(accounting, "LEDGER_WRITE_TIMEOUT_S", 0.1)

    async def _call():
        return await accounting.tracked_message(
            consumer="swim:parse", subject="luka@example.com",
            model_ref="anthropic:claude-haiku-4-5-20251001", effort="none", system="s", prompt="p",
            output_format=_Out, max_tokens=100, client=_StubClient(),
        )

    started = time.monotonic()
    try:
        response = anyio.run(_call)
        elapsed = time.monotonic() - started
    finally:
        released.set()

    assert entered.is_set()          # the write really was attempted
    assert response is not None      # ...and the result came back anyway
    assert elapsed < 5.0             # not joined to the stuck writer


def test_tracked_message_rejects_malformed_consumer_before_spending():
    async def _call():
        return await accounting.tracked_message(
            consumer="SwimParse", subject="luka@example.com",
            model_ref="anthropic:claude-haiku-4-5-20251001", effort="none", system="s", prompt="p",
            output_format=_Out, max_tokens=100, client=_StubClient(),
        )

    with pytest.raises(ValueError, match="consumer"):
        anyio.run(_call)


class _EchoNormalisingClient:
    """A Responses-dialect client whose reply echoes a DIFFERENT model id than asked.

    Not hypothetical: providers routinely normalise an alias to a canonical id, and
    Meta's two Muse tiers are one model behind two data licences whose ids are prefixes
    of one another.
    """

    def __init__(self, echoed: str):
        self.responses = SimpleNamespace(parse=self._parse)
        self._echoed = echoed

    async def _parse(self, **kwargs):
        return SimpleNamespace(
            output_parsed=_Out(value="ok"),
            model=self._echoed,
            status="completed",
            output=[],
            usage=SimpleNamespace(
                input_tokens=5_540_000,
                output_tokens=2_000,
                input_tokens_details=SimpleNamespace(cached_tokens=4_800_000),
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
                model_dump=lambda mode=None: {"echoed": self._echoed},
            ),
        )


def test_the_bounded_path_prices_the_ref_it_asked_for_not_the_one_echoed_back(monkeypatch):
    """A response's echoed model id must not choose the rate card.

    The concrete defect: `meta:muse-spark-1.3` is a strict PREFIX of
    `meta:muse-spark-1.3-contributor`, and the two are the same model behind two data
    licences priced 12.5x/21.25x/75x apart. So a contributor request whose response
    echoes the base id — an ordinary normalisation — used to select the STANDARD card
    and bill 19.7x high, stamped `cost_source="computed"` as though it were authoritative.

    That went unnoticed for as long as it did because it was harmless while no two
    registered refs could be confused: an unrecognised echo prices to
    `cost_source="unknown"`, which is a VISIBLE gap. Meta turned a visible gap into a
    confident wrong number, which is the failure this whole module is written against.
    """
    recorded: list = []
    monkeypatch.setattr(
        accounting, "record_cost_events", lambda *, subject, events: recorded.extend(events)
    )

    async def _call():
        return await accounting.tracked_message(
            consumer="swim:parse", subject="luka@example.com",
            model_ref="meta:muse-spark-1.3-contributor", effort="minimal",
            system="s", prompt="p", output_format=_Out, max_tokens=100,
            client=_EchoNormalisingClient(echoed="muse-spark-1.3"),
        )

    result = anyio.run(_call)

    # The echo is still surfaced to the caller — it is real information about what served.
    assert result.model == "muse-spark-1.3"

    assert len(recorded) == 1
    event = recorded[0]
    # ...but the LEDGER records, and prices, the tier we actually asked for.
    assert event.model == "muse-spark-1.3-contributor"
    assert event.cost_source == "computed"
    # 740k uncached * 0.10 + 4.8M read * 0.002 + 2k out * 0.20, all per million.
    assert event.cost_usd == pytest.approx(0.0840, abs=1e-4)
    # The standard card would have said $1.6535 — the 19.7x this test exists to prevent.
    assert event.cost_usd < 0.5


# ── the prompt-cache key ─────────────────────────────────────────────────────


class _ResponsesClient:
    """A Responses-dialect client that records what it was asked."""

    def __init__(self):
        self.calls: list[dict] = []
        self.responses = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            output_parsed=_Out(value="ok"), model="muse-spark-1.3-contributor",
            status="completed", output=[], usage=None,
        )


def test_every_bounded_call_is_cache_grouped_by_its_consumer(monkeypatch):
    """The same at the bounded chokepoint: the swim parse asks as `traen:swim:parse`."""
    monkeypatch.setattr(accounting, "record_cost_events", lambda **_: None)
    client = _ResponsesClient()

    async def _call():
        return await accounting.tracked_message(
            consumer="swim:parse", subject="luka@example.com",
            model_ref="meta:muse-spark-1.3-contributor", effort="xhigh", system="s", prompt="p",
            output_format=_Out, max_tokens=100, client=client,
        )

    anyio.run(_call)
    assert client.calls[0]["prompt_cache_key"] == "traen:swim:parse"
