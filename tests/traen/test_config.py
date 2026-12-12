
import pytest
from pydantic import ValidationError

from traen.config import TraenSettings


def test_settings_ignore_an_on_disk_dotenv(tmp_path, monkeypatch):
    """The suite is hermetic w.r.t. ``.env`` — see the dotenv note in conftest.

    pydantic-settings resolves ``env_file`` against the CWD and reads the file
    itself, without exporting into ``os.environ`` — so ``monkeypatch.delenv``
    cannot clear what a populated repo ``.env`` supplies, and any test asserting on
    an ABSENT setting passes in CI (which has no ``.env``) while failing on a
    developer machine that has one. This test manufactures that ``.env`` instead of
    depending on the developer having one, so CI catches a regression it would
    otherwise be structurally blind to.
    """
    (tmp_path / ".env").write_text(
        "GOOGLE_CLIENT_ID=from-dotenv.apps.googleusercontent.com\n"
        "GOOGLE_CLIENT_SECRET=from-dotenv\n"
        "GARMIN_VAULT_KEY=from-dotenv\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)  # env_file=".env" is relative to the CWD
    for var in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GARMIN_VAULT_KEY"):
        monkeypatch.delenv(var, raising=False)

    s = TraenSettings()  # the production construction path — no _env_file escape hatch
    assert s.google_client_id is None and s.google_client_secret is None
    assert s.garmin_vault_key is None

    # …and the process environment still wins, so monkeypatch.setenv keeps working.
    monkeypatch.setenv("GARMIN_VAULT_KEY", "from-env")
    assert TraenSettings().garmin_vault_key == "from-env"


def test_every_model_setting_is_resolved_at_construction():
    """No ``*_model`` setting may escape ``_validate_model_refs``.

    Same failure shape as the boot preflight's (see
    ``tests/traen/app/test_model_runtime_preflight.py``): a surface missing from a
    hand-written list is not caught anywhere, so its typo'd or unregistered ref
    survives to the run that spends on it. So this
    walks the settings class instead: a surface added later is covered here from the
    moment its field exists.
    """
    fields = [name for name in TraenSettings.model_fields if name.endswith("_model")]
    assert fields, "no *_model settings found — has the naming convention changed?"

    for field in fields:
        with pytest.raises(ValidationError) as excinfo:
            TraenSettings(_env_file=None, **{field: "not-a-registered-model"})
        assert field in str(excinfo.value), f"{field} is not resolved at construction"


def test_a_settings_error_never_prints_another_settings_value(monkeypatch):
    """A validator's refusal names its own setting; the input it was given (every other setting,
    the secrets among them) is never in the error's text."""
    planted = "zq9x-planted-secret"
    monkeypatch.setenv("SESSION_SECRET", planted)
    with pytest.raises(ValidationError) as excinfo:
        TraenSettings(_env_file=None, session_secret=planted, google_client_secret=planted,
                      vapid_subject="mailto:coach@traen.org")
    text = str(excinfo.value)
    assert "VAPID_PRIVATE_KEY" in text
    assert planted[:4] not in text and "input_value" not in text
