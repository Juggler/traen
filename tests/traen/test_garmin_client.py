import io
import zipfile
from unittest.mock import MagicMock, patch

import garminconnect
import pytest

from traen.sync.garmin_client import GarminAuthError, create_garmin_client, download_fit


def test_missing_credentials_raise_clear_error(tmp_path):
    with pytest.raises(GarminAuthError, match="GARMIN_EMAIL"):
        create_garmin_client(email=None, password=None, token_dir=tmp_path / "tokens")


def test_bad_credentials_raise_garmin_auth_error(tmp_path):
    """GarminConnectAuthenticationError from login() becomes GarminAuthError."""
    token_dir = tmp_path / "tokens"

    stub = MagicMock()
    stub.return_value.login.side_effect = garminconnect.GarminConnectAuthenticationError(
        "Authentication failed: 401"
    )

    with patch("traen.sync.garmin_client.Garmin", stub):
        with pytest.raises(GarminAuthError, match="401"):
            create_garmin_client(email="x@y.z", password="p", token_dir=token_dir)


def test_successful_login_uses_documented_tokenstore_call(tmp_path):
    """Regression: persistence goes through the documented public entry point
    login(tokenstore=...), which loads the cache, falls back to SSO, and saves
    tokens — not by reaching into the implementation-detail client.client.dump()
    (and never the non-existent client.garth.dump() of older versions)."""
    token_dir = tmp_path / "tokens"

    stub = MagicMock()
    client = stub.return_value
    client.login.return_value = (None, None)  # clean success, no MFA

    with patch("traen.sync.garmin_client.Garmin", stub):
        result = create_garmin_client(email="x@y.z", password="p", token_dir=token_dir)

    assert result is client
    client.login.assert_called_once_with(tokenstore=str(token_dir))
    assert not client.garth.dump.called  # the old, broken call site


def test_rate_limit_raises_actionable_error(tmp_path):
    """429 is surfaced as a rate-limit message, not a credential problem."""
    token_dir = tmp_path / "tokens"

    stub = MagicMock()
    stub.return_value.login.side_effect = garminconnect.GarminConnectTooManyRequestsError(
        "429 Too Many Requests"
    )

    with patch("traen.sync.garmin_client.Garmin", stub):
        with pytest.raises(GarminAuthError, match="rate-limit"):
            create_garmin_client(email="x@y.z", password="p", token_dir=token_dir)


def test_captcha_connection_error_not_blamed_on_credentials(tmp_path):
    """CAPTCHA/bot-protection (GarminConnectConnectionError) must not be reported
    as a bad-credential failure."""
    token_dir = tmp_path / "tokens"

    stub = MagicMock()
    stub.return_value.login.side_effect = garminconnect.GarminConnectConnectionError(
        "All login strategies exhausted: CAPTCHA_REQUIRED"
    )

    with patch("traen.sync.garmin_client.Garmin", stub):
        with pytest.raises(GarminAuthError, match="NOT a credential"):
            create_garmin_client(email="x@y.z", password="p", token_dir=token_dir)


def _zip_with(names_to_bytes: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in names_to_bytes.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_download_fit_extracts_fit_from_original_zip():
    """0.3.2's download_activity(ORIGINAL) returns a zip; we extract the .fit."""
    fit = b"\x0e\x10\x00\x00.FIT-payload"
    client = MagicMock()
    client.download_activity.return_value = _zip_with({"98765.fit": fit})

    assert download_fit(client, 98765) == fit


def test_download_fit_returns_none_when_zip_has_no_fit():
    client = MagicMock()
    client.download_activity.return_value = _zip_with({"notes.txt": b"no fit here"})

    assert download_fit(client, 1) is None


def test_download_fit_returns_none_when_not_a_zip():
    client = MagicMock()
    client.download_activity.return_value = b"definitely-not-a-zip"

    assert download_fit(client, 1) is None
