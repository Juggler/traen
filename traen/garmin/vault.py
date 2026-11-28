"""Fernet encryption for per-user Garmin secrets (step 6).

The single place plaintext Garmin credentials/tokens exist in the app. The key is
``settings.garmin_vault_key`` (a urlsafe-base64 32-byte Fernet key) — kept in the
app's secret store and nowhere else (the freshener Worker never holds it; it gets
already-decrypted refresh material over the internal endpoint). No key → the vault
refuses, fail-closed, rather than storing plaintext.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from traen.config import get_settings


class VaultError(RuntimeError):
    """The vault key is missing/invalid, or a value could not be decrypted."""


def _fernet() -> Fernet:
    key = get_settings().garmin_vault_key
    if not key:
        raise VaultError(
            "garmin_vault_key is not set — cannot encrypt/decrypt Garmin secrets. "
            "Generate one with `python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\"` and set GARMIN_VAULT_KEY."
        )
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:
        raise VaultError(f"garmin_vault_key is not a valid Fernet key: {exc}") from exc


def encrypt(plaintext: str) -> str:
    """Encrypt a secret → ciphertext string (safe to store)."""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(ciphertext: str) -> str:
    """Decrypt a stored ciphertext → plaintext, or raise VaultError."""
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise VaultError("could not decrypt Garmin secret (wrong key or corrupt data)") from exc
