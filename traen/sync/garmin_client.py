"""Garmin Connect client factory with on-disk token reuse.

Authenticate once; subsequent runs resume from cached tokens so sync does not
re-run the SSO login (which Garmin's anti-bot layer rate-limits and CAPTCHA-gates
regardless of credential correctness).

API (garminconnect 0.3.2 — native SSO, no separate ``garth`` package). Per the
library docs, ``login(tokenstore=...)`` is the single documented entry point:
    client = Garmin(email, password, prompt_mfa=cb)
    client.login(tokenstore=str(token_dir))
        # 1) loads cached tokens from <token_dir>/garmin_tokens.json if present
        #    (no SSO, no rate-limit risk);
        # 2) on miss/stale, performs SSO login, invoking cb if MFA is required;
        # 3) persists fresh tokens back to <token_dir>/garmin_tokens.json (0600).
Validated against /cyberjunky/python-garminconnect docs and the installed source.
"""

import io
import sys
import zipfile
from pathlib import Path

from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from traen.db.errors import safe_text


class GarminAuthError(Exception):
    pass


def _prompt_mfa() -> str:
    """Read a Garmin MFA code from the terminal.

    Garmin sends a code (email/authenticator) when MFA is enabled. This only
    works when sync runs interactively; headless runs must rely on a token
    cache minted earlier from an interactive session.
    """
    if not getattr(sys.stdin, "isatty", lambda: False)():
        raise GarminAuthError(
            "Garmin requires an MFA code but sync is running non-interactively. "
            "Run `traen sync` once in an interactive terminal to enter the code; "
            "this caches a token so future (including headless) runs skip login."
        )
    return input("Garmin MFA code (from your authenticator/email): ").strip()


def create_garmin_client(
    email: str | None,
    password: str | None,
    token_dir: Path,
) -> Garmin:
    """Return an authenticated Garmin client.

    Resumes from cached tokens when available; otherwise performs a credential
    SSO login (handling MFA interactively) and caches the tokens for next time.

    Args:
        email: Garmin account e-mail (GARMIN_EMAIL in .env).
        password: Garmin account password (GARMIN_PASSWORD in .env).
        token_dir: Directory where Garmin SSO token files are stored/loaded.

    Raises:
        GarminAuthError: When no cached tokens exist and credentials are
            missing, when Garmin's anti-bot defenses block the login (429 rate
            limit / CAPTCHA), or when Garmin rejects the supplied credentials.
    """
    token_dir = Path(token_dir)

    # Without a token cache, credential SSO is the only path — fail early and
    # clearly if we have neither.
    if not token_dir.exists() and not (email and password):
        raise GarminAuthError(
            "No cached Garmin tokens and no credentials. "
            "Set GARMIN_EMAIL and GARMIN_PASSWORD in .env."
        )

    # The documented one-call flow: load cache → SSO fallback → persist. Classify
    # failures so the message reflects the real cause, not a blanket "bad password".
    try:
        client = Garmin(email or None, password or None, prompt_mfa=_prompt_mfa)
        client.login(tokenstore=str(token_dir))
    except GarminConnectTooManyRequestsError as e:
        raise GarminAuthError(
            f"Garmin is rate-limiting this IP (429): {e}. "
            "This is not a credential problem. Stop retrying — repeated attempts "
            "extend the block. Wait ~1 hour, then run `traen sync` once. After a "
            "token cache exists, future syncs won't re-login."
        ) from e
    except GarminConnectAuthenticationError as e:
        raise GarminAuthError(
            f"Garmin rejected authentication: {e}. "
            "Verify GARMIN_EMAIL/GARMIN_PASSWORD, and enter the MFA code if prompted."
        ) from e
    except GarminConnectConnectionError as e:
        raise GarminAuthError(
            f"Garmin blocked the automated login (bot protection — likely CAPTCHA): {e}. "
            "This is NOT a credential problem. Wait for any rate limit to clear, sign in "
            "once via the Garmin Connect website/app from this network, then run `traen sync` "
            "in an interactive terminal to mint and cache a token."
        ) from e
    except GarminAuthError:
        raise  # _prompt_mfa already produced an actionable message
    except Exception as e:
        raise GarminAuthError(f"Garmin login failed: {safe_text(e)}") from e

    return client


def download_fit(client: Garmin, activity_id: str | int) -> bytes | None:
    """Return an activity's original ``.fit`` bytes, or None if unavailable.

    garminconnect 0.3.2 has no ``download_fit``. ``download_activity(..., ORIGINAL)``
    returns the zip Garmin stores (per its docs, "up to user to extract it"), so
    we extract the first ``.fit`` member. Activities with no device ``.fit`` (e.g.
    manual entries) return None, which the caller treats as "no stream data".
    """
    raw = client.download_activity(
        str(activity_id), dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL
    )
    if not raw:
        return None
    buf = io.BytesIO(raw)
    if not zipfile.is_zipfile(buf):
        return None
    with zipfile.ZipFile(buf) as zf:
        fit_names = [n for n in zf.namelist() if n.lower().endswith(".fit")]
        return zf.read(fit_names[0]) if fit_names else None
