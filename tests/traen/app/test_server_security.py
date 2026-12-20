"""The browser session-cookie hardening (step 4c review): oauth mode must refuse
the insecure dev default secret, else a forged session for any provisioned email
would bypass Google login."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from traen.app.server import build_app
from traen.config import DEV_SESSION_SECRET


def test_oauth_mode_refuses_default_session_secret(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "oauth")
    monkeypatch.setenv("SESSION_SECRET", DEV_SESSION_SECRET)
    with pytest.raises(RuntimeError, match="insecure dev default"):
        build_app()


@pytest.mark.parametrize("secret", ["", "   ", "\t\n", f" {DEV_SESSION_SECRET}\n"])
def test_oauth_mode_refuses_an_empty_blank_or_padded_dev_session_secret(monkeypatch, secret):
    """An empty secret would sign cookies, OAuth tokens and brief tokens with a key anyone can
    derive; the refusal names the setting, never its value."""
    monkeypatch.setenv("AUTH_MODE", "oauth")
    monkeypatch.setenv("SESSION_SECRET", secret)
    # The other preflights pass, so only the secret can refuse.
    monkeypatch.setattr("traen.app.server._assert_model_runtime", lambda: None)
    monkeypatch.setattr("traen.app.server._assert_rls_enforcing_role", lambda: None)
    with pytest.raises(RuntimeError, match="SESSION_SECRET") as refused:
        build_app()
    assert DEV_SESSION_SECRET not in str(refused.value)


@pytest.mark.parametrize("secret", [None, "", "   ", f"{DEV_SESSION_SECRET} "])
def test_https_refuses_a_blank_or_dev_session_secret_whatever_the_mode(monkeypatch, secret):
    """Served over HTTPS the app is public, so a container that lost its AUTH_MODE (and so runs
    as "dev") still refuses the secret anyone can derive."""
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.setenv("APP_BASE_URL", "https://traen.example.com")
    if secret is None:
        monkeypatch.delenv("SESSION_SECRET", raising=False)
    else:
        monkeypatch.setenv("SESSION_SECRET", secret)
    with pytest.raises(RuntimeError, match="SESSION_SECRET") as refused:
        build_app()
    assert DEV_SESSION_SECRET not in str(refused.value)


def test_dev_mode_over_https_boots_with_a_real_secret(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "dev")
    monkeypatch.setenv("APP_BASE_URL", "https://traen.example.com")
    monkeypatch.setenv("SESSION_SECRET", "a-real-secret")
    build_app()  # must not raise


@pytest.mark.parametrize("mode", ["production", "OAuth", ""])
def test_an_unknown_auth_mode_refuses_to_boot(monkeypatch, mode):
    """Only "dev" and "oauth" exist: any other value would skip every oauth preflight while the
    browser session cookie is still accepted."""
    monkeypatch.setenv("AUTH_MODE", mode)
    with pytest.raises(ValidationError, match="auth_mode"):
        build_app()


def test_dev_mode_allows_default_session_secret(monkeypatch):
    # The whole existing app-test suite builds in dev mode with the default secret;
    # this just pins that the guard is scoped to oauth (production) mode.
    monkeypatch.setenv("AUTH_MODE", "dev")
    monkeypatch.setenv("SESSION_SECRET", DEV_SESSION_SECRET)
    build_app()  # must not raise


def _clear_agent_auth(monkeypatch):
    """Clear every provider credential the boot preflight looks for.

    ``_assert_model_runtime`` reads ``os.environ`` directly rather than through
    settings, so ``delenv`` is genuinely enough here — unlike the settings-backed
    guards elsewhere, which a developer's local ``.env`` file quietly defeats.
    """
    for var in (
        "ANTHROPIC_API_KEY",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)


def test_oauth_mode_refuses_missing_claude_auth(monkeypatch):
    """An ``anthropic:`` surface without Claude auth must fail at boot, not on the
    first swim report an athlete logs.

    The preflight only demands what the CONFIGURED refs actually need, so this
    pins the swim parse to Anthropic. The pin keeps the test about the gate regardless
    of which vendor serves the shipped defaults.
    """
    monkeypatch.setenv("AUTH_MODE", "oauth")
    monkeypatch.setenv("SESSION_SECRET", "a-real-secret")
    for ref in ("SWIM_PARSE_MODEL", "SWIM_PARSE_ESCALATION_MODEL"):
        monkeypatch.setenv(ref, "anthropic:claude-opus-5")
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "none")
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "16000")
    _clear_agent_auth(monkeypatch)
    with pytest.raises(RuntimeError, match="Claude API auth"):
        build_app()


def test_oauth_mode_refuses_missing_openai_key(monkeypatch):
    """The same gate on the other side of the port.

    A deploy whose configured refs name OpenAI must refuse to boot without
    OPENAI_API_KEY rather than fail on the first parse. The swim parse is pinned to an
    ``openai:`` ref here so the Anthropic branch — which runs FIRST and would raise
    about Claude auth instead — is out of the way: this test is about the OpenAI branch
    regardless of which vendor serves the shipped defaults. The coach chat is Claude's alone (D298), so the
    Anthropic key is set and the OpenAI branch is the one left to fail.
    """
    monkeypatch.setenv("AUTH_MODE", "oauth")
    monkeypatch.setenv("SESSION_SECRET", "a-real-secret")
    for ref in ("SWIM_PARSE_MODEL", "SWIM_PARSE_ESCALATION_MODEL", "SHOE_PICK_MODEL"):
        monkeypatch.setenv(ref, "openai:gpt-5.6-sol")
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "high")
    _clear_agent_auth(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        build_app()


def test_dev_mode_skips_agent_runtime_check(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "dev")
    _clear_agent_auth(monkeypatch)
    build_app()  # must not raise
