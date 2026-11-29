"""The boot preflight must see EVERY model-bearing surface, not the ones someone
remembered to list.

``_assert_model_runtime`` derives the provider keys a deploy needs from the configured
model refs. A surface it does not read is a surface whose provider key can be missing at
boot with nothing said — and the miss surfaces at spend time, on that surface's own
traffic. (The strategy rung, added 2026-08-22, sat exactly there until the in-app agents'
refs were derived from their registry; since the agents went, the swim parse's two refs
and the shoe pick's are the only surfaces.)

``test_preflight_reads_every_model_setting`` pins the field list against the settings
class itself, so a surface added later cannot skip the gate. (A pytest test rather than
a harness check on purpose: the suite already imports ``traen.app.server``, while
``check_repo --fast`` — the ~1 s pre-push gate — does not.)
"""

from __future__ import annotations

import pytest

from traen.app.server import _assert_model_runtime, configured_providers, model_ref_fields
from traen.config import TraenSettings, get_settings

_OPENAI_REF = "openai:gpt-5.6-sol"
_ANTHROPIC_REF = "anthropic:claude-opus-5"
_META_REF = "meta:muse-spark-1.3-contributor"


def _pin_every_surface_to_openai(monkeypatch, *, effort: str = "none") -> None:
    """Put the whole deployment on one provider, so a single moved surface is the
    only thing that can pull a second provider's key into the preflight's demand."""
    for field in model_ref_fields():
        monkeypatch.setenv(field.upper(), _OPENAI_REF)
    monkeypatch.setenv("SWIM_PARSE_EFFORT", effort)
    monkeypatch.setenv("SHOE_PICK_EFFORT", effort)  # the shoe default (high) is not every model's rung
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "16000")  # a ceiling every vendor's transport can send
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    for var in (
        "ANTHROPIC_API_KEY",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
    ):
        monkeypatch.delenv(var, raising=False)


def test_single_provider_deployment_boots(monkeypatch):
    """The control: with every surface on OpenAI, missing Claude auth is fine.

    Without this the raise below would prove nothing — a rig that always raises reads
    the same as a preflight that works.
    """
    _pin_every_surface_to_openai(monkeypatch)
    assert configured_providers(get_settings()) == {"openai"}
    _assert_model_runtime()  # must not raise


@pytest.mark.parametrize("field", ["swim_parse_model", "swim_parse_escalation_model", "shoe_pick_model"])
def test_every_surface_reaches_the_preflight(monkeypatch, field):
    """Moving ANY surface to a provider whose key is unset must fail at boot."""
    _pin_every_surface_to_openai(monkeypatch)
    monkeypatch.setenv(field.upper(), _ANTHROPIC_REF)

    assert configured_providers(get_settings()) == {"openai", "anthropic"}
    with pytest.raises(RuntimeError, match="Claude API auth"):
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


def test_a_meta_surface_demands_metas_own_key(monkeypatch):
    """Meta rides the same Responses dialect as OpenAI but is a separate vendor with a
    separate credential, so an OpenAI key in the environment must not satisfy it.

    The shared effort is ``high``, which both vendors serve on the bounded transport, so
    moving one ref to Meta passes settings construction and reaches the preflight.
    """
    _pin_every_surface_to_openai(monkeypatch, effort="high")
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", _META_REF)

    assert configured_providers(get_settings()) == {"openai", "meta"}
    with pytest.raises(RuntimeError, match="MODEL_API_KEY"):
        _assert_model_runtime()

    # And with the key present the same deployment boots — otherwise the raise above
    # would only prove that something, somewhere, was unhappy.
    monkeypatch.setenv("MODEL_API_KEY", "test-meta-key")
    _assert_model_runtime()


def test_a_meta_swim_parse_fails_at_settings_construction_not_at_spend(monkeypatch):
    """An explicit ``none`` override is invalid for Spark and fails before spend.

    The shared effort must work for BOTH parser refs. ``minimal`` works for Meta
    but not OpenAI, whereas ``high`` and ``xhigh`` are supported by both vendors.
    Here the fixture starts at ``none`` to exercise both invalid transitions.
    """
    _pin_every_surface_to_openai(monkeypatch)
    monkeypatch.setenv("MODEL_API_KEY", "test-meta-key")
    monkeypatch.setenv("SWIM_PARSE_MODEL", "meta:muse-spark-1.3")

    with pytest.raises(ValueError, match="swim_parse_model"):
        TraenSettings()

    # Lowering to minimal fixes the Meta primary but invalidates the OpenAI retry.
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "minimal")
    with pytest.raises(ValueError, match="swim_parse_escalation_model"):
        TraenSettings()

    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", "meta:muse-spark-1.3")
    settings = TraenSettings()
    assert settings.swim_parse_model == "meta:muse-spark-1.3"
    assert settings.swim_parse_effort == "minimal"


def test_max_effort_on_a_meta_swim_parse_fails_at_settings_construction(monkeypatch):
    """Muse Spark's ladder stops at ``xhigh`` — ``max`` is not expensive, it does not
    exist. Catching it here is the difference between a deploy that refuses to come up
    and a swim report that 400s after the athlete logged it."""
    _pin_every_surface_to_openai(monkeypatch)
    monkeypatch.setenv("MODEL_API_KEY", "test-meta-key")
    monkeypatch.setenv("SWIM_PARSE_MODEL", _META_REF)
    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", _META_REF)

    monkeypatch.setenv("SWIM_PARSE_EFFORT", "max")
    with pytest.raises(ValueError, match="swim_parse_model"):
        TraenSettings()

    monkeypatch.setenv("SWIM_PARSE_EFFORT", "xhigh")
    assert TraenSettings().swim_parse_effort == "xhigh"


def test_the_default_deployment_is_spark_for_swims_and_haiku_for_shoes_and_needs_both_keys(monkeypatch):
    """Cover the full default deployment: the swim parse and its retry on Spark at xhigh, the shoe pick on
    Claude Haiku 5.5 with thinking off (WP45), and the two keys that boot it."""
    model_fields = {name for name in TraenSettings.model_fields if name.endswith("_model")}
    effort_fields = {name for name in TraenSettings.model_fields if name.endswith("_effort")}
    for field in model_fields | effort_fields:
        monkeypatch.delenv(field.upper(), raising=False)
    for credential in (
        "MODEL_API_KEY",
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
        "swim_parse_model": "meta:muse-spark-1.3-contributor",
        "swim_parse_escalation_model": "meta:muse-spark-1.3-contributor",
        "swim_parse_effort": "xhigh",
        "shoe_pick_model": "anthropic:claude-haiku-5-5",
        "shoe_pick_effort": "high",
    }
    assert configured_providers(settings) == {"meta", "anthropic"}
    monkeypatch.setenv("MODEL_API_KEY", "test-meta-key")
    with pytest.raises(RuntimeError, match="Claude API auth"):
        _assert_model_runtime()
    monkeypatch.delenv("MODEL_API_KEY")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    with pytest.raises(RuntimeError, match="MODEL_API_KEY"):
        _assert_model_runtime()

    monkeypatch.setenv("MODEL_API_KEY", "test-meta-key")
    _assert_model_runtime()


def test_an_anthropic_swim_parse_under_the_spark_ceiling_fails_at_settings_construction(monkeypatch):
    """Spark's 128 000 output ceiling is more than the Anthropic SDK sends without streaming, so a swim parse
    moved to Claude with the ceiling left behind would fail every parse in transport. It fails here instead,
    naming the ceiling's setting; a ceiling inside the bound boots."""
    _pin_every_surface_to_openai(monkeypatch)
    monkeypatch.setenv("SWIM_PARSE_MODEL", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", "anthropic:claude-sonnet-5-5")
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "high")
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "128000")
    with pytest.raises(ValueError, match="swim_parse_max_tokens"):
        TraenSettings()
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "16000")
    assert TraenSettings().swim_parse_max_tokens == 16_000
