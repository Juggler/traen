"""The boot preflight must see EVERY model-bearing surface, not the ones someone
remembered to list.

``_assert_model_runtime`` derives the provider keys a deploy needs from the configured
model refs. A surface it does not read is a surface whose provider key can be missing at
boot with nothing said — and the miss surfaces at spend time, on that surface's own
traffic. (The strategy rung, added 2026-08-22, sat exactly there until the in-app agents'
refs were derived from their registry; since the agents went, the swim parse's two refs,
the shoe pick's and the coach chat's, which is Claude's alone, are the surfaces.)

``test_preflight_reads_every_model_setting`` pins the field list against the settings
class itself, so a surface added later cannot skip the gate. (A pytest test rather than
a harness check on purpose: the suite already imports ``traen.app.server``, while
``check_repo --fast`` does not.)
"""

from __future__ import annotations

import pytest

from traen.app.server import _assert_model_runtime, configured_providers, model_ref_fields
from traen.config import TraenSettings, get_settings
from traen.llm import pricing

_OPENAI_REF = "openai:gpt-5.6-sol"


def _pin_every_surface_to_claude(monkeypatch) -> None:
    """The whole deployment on one provider, Claude (the defaults; the coach chat can be on no other, D298),
    with only the Anthropic key: a single surface moved to another vendor is then the only thing that can pull
    that vendor's key into the preflight's demand."""
    for field in TraenSettings.model_fields:
        if field.endswith(("_model", "_effort")):
            monkeypatch.delenv(field.upper(), raising=False)
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "16000")  # a ceiling every vendor's transport can send
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_single_provider_deployment_boots(monkeypatch):
    """The control: with every surface on Claude, a missing OpenAI key is fine.

    Without this the raise below would prove nothing — a rig that always raises reads
    the same as a preflight that works.
    """
    _pin_every_surface_to_claude(monkeypatch)
    assert configured_providers(get_settings()) == {"anthropic"}
    _assert_model_runtime()  # must not raise


@pytest.mark.parametrize("field", ["swim_parse_model", "swim_parse_escalation_model", "shoe_pick_model"])
def test_every_surface_reaches_the_preflight(monkeypatch, field):
    """Moving ANY surface that may move to a provider whose key is unset must fail at boot (the coach chat
    cannot move: ``test_a_coach_chat_on_another_vendor_fails_at_settings_construction``)."""
    _pin_every_surface_to_claude(monkeypatch)
    monkeypatch.setenv(field.upper(), _OPENAI_REF)

    assert configured_providers(get_settings()) == {"openai", "anthropic"}
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        _assert_model_runtime()


def test_preflight_reads_every_model_setting():
    """Every ``*_model`` setting is a surface that spends money, so every one of them
    must reach the preflight.

    Equality, not containment, in both directions: a field listed here that no longer
    exists on the settings would make ``configured_providers`` raise at boot on a
    ``getattr`` — a preflight that crashes the deploy it was written to protect.
    """
    declared = {name for name in TraenSettings.model_fields if name.endswith("_model")}
    fields = model_ref_fields()

    assert len(fields) == len(set(fields)), f"duplicate fields in model_ref_fields(): {fields}"
    assert set(fields) == declared


def test_a_shared_swim_parse_effort_one_ref_cannot_serve_fails_at_settings_construction(monkeypatch):
    """Both parse attempts share one effort, so it must be a rung BOTH refs take, and a pair
    that disagrees fails before spend. Sonnet 5.5 refuses ``none`` (thinking off), which the
    OpenAI retry takes; ``high`` both serve."""
    _pin_every_surface_to_claude(monkeypatch)
    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", _OPENAI_REF)
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "none")

    with pytest.raises(ValueError, match="swim_parse_model"):
        TraenSettings()

    monkeypatch.setenv("SWIM_PARSE_EFFORT", "high")
    settings = TraenSettings()
    assert settings.swim_parse_model == "anthropic:claude-sonnet-5-5"
    assert settings.swim_parse_effort == "high"


def test_the_default_deployment_is_claude_alone_and_needs_only_the_anthropic_key(monkeypatch):
    """Cover the full default deployment: the swim parse and its retry on Claude Sonnet 5.5 at effort high
    (D199), the shoe pick on Haiku 5.5 at high (WP46), the coach chat on Opus 5.5 at high (D298, D300), and
    the one key that boots it: another vendor's key does not."""
    model_fields = {name for name in TraenSettings.model_fields if name.endswith("_model")}
    effort_fields = {name for name in TraenSettings.model_fields if name.endswith("_effort")}
    for field in model_fields | effort_fields:
        monkeypatch.delenv(field.upper(), raising=False)
    for credential in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
    ):
        monkeypatch.delenv(credential, raising=False)

    settings = get_settings()
    defaults = {field: getattr(settings, field) for field in model_fields | effort_fields}
    assert defaults == {
        "swim_parse_model": "anthropic:claude-sonnet-5-5",
        "swim_parse_escalation_model": "anthropic:claude-sonnet-5-5",
        "swim_parse_effort": "high",
        "shoe_pick_model": "anthropic:claude-haiku-5-5",
        "shoe_pick_effort": "high",
        "coach_model": "anthropic:claude-opus-5-6",
        "coach_effort": "high",
    }
    assert configured_providers(settings) == {"anthropic"}
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    with pytest.raises(RuntimeError, match="Claude API auth"):
        _assert_model_runtime()
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    _assert_model_runtime()


def test_an_anthropic_swim_parse_under_the_spark_ceiling_fails_at_settings_construction(monkeypatch):
    """Meta Spark's 128 000 output ceiling (the parse's until D199) is more than the Anthropic SDK sends
    without streaming, so a swim parse moved to Claude with the ceiling left behind would fail every parse in
    transport. It fails here instead, naming the ceiling's setting; a ceiling inside the bound boots."""
    _pin_every_surface_to_claude(monkeypatch)
    monkeypatch.setenv("SWIM_PARSE_MODEL", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", "anthropic:claude-sonnet-5-5")
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "high")
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "128000")
    with pytest.raises(ValueError, match="swim_parse_max_tokens"):
        TraenSettings()
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "16000")
    assert TraenSettings().swim_parse_max_tokens == 16_000


def test_a_coach_chat_on_another_vendor_fails_at_settings_construction(monkeypatch):
    """The coach chat's requests are Anthropic's Messages API (compaction, the cache, a system line, D298): a
    coach model of another vendor would fail its first turn, so it fails here; a Claude one boots."""
    monkeypatch.setenv("COACH_MODEL", "openai:gpt-5.6-sol")
    with pytest.raises(ValueError, match="not a Claude model"):
        TraenSettings()
    monkeypatch.setenv("COACH_MODEL", "anthropic:claude-opus-5-5")
    assert TraenSettings().coach_model == "anthropic:claude-opus-5-5"


def test_a_coach_model_with_no_rate_card_fails_the_boot(monkeypatch):
    """Every turn's ledger row is priced from the model's rate card, and the monthly cap and the Coach cost card
    sum those rows (D300, D304): an unpriced coach model would read as nothing spent, so the boot fails."""
    _pin_every_surface_to_claude(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.setattr("traen.llm.pricing.CARDS", {
        ref: card for ref, card in pricing.CARDS.items() if ref != "anthropic:claude-opus-5-6"})
    monkeypatch.setenv("COACH_MODEL", "anthropic:claude-opus-5-6")
    with pytest.raises(RuntimeError, match="no rate card"):
        _assert_model_runtime()
    monkeypatch.setenv("COACH_MODEL", "anthropic:claude-opus-5-5")
    _assert_model_runtime()
