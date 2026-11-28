"""Marshal a garminconnect token store to/from a single blob (step 6).

``garminconnect``/``garth`` persist the OAuth tokens as files in a token directory
(the exact filenames are a library detail). Rather than couple to that layout, we
capture the **whole directory** as a JSON map ``{filename: text}`` — the blob we
store encrypted in ``garmin_credentials.token_enc`` — and re-materialize the
directory from it before each login. Version-agnostic: whatever files the library
writes round-trip intact.
"""

from __future__ import annotations

import json
from pathlib import Path


def dump_token_dir(token_dir: Path) -> str:
    """Serialize every file in ``token_dir`` to a JSON blob. Raises if empty."""
    token_dir = Path(token_dir)
    files = {p.name: p.read_text(encoding="utf-8") for p in sorted(token_dir.iterdir()) if p.is_file()}
    if not files:
        raise ValueError("no token files were produced by the Garmin login")
    return json.dumps(files)


def load_token_dir(blob: str, token_dir: Path) -> None:
    """Write a blob (from ``dump_token_dir``) back out as files in ``token_dir``."""
    token_dir = Path(token_dir)
    token_dir.mkdir(parents=True, exist_ok=True)
    for name, content in json.loads(blob).items():
        (token_dir / name).write_text(content, encoding="utf-8")


# ── DI-token view (what the freshener refresh grant needs) ───────────────────
# garminconnect 0.3.2 stores the token as a single ``garmin_tokens.json`` file =
# ``{"di_token", "di_refresh_token", "di_client_id"}`` (verified against the
# installed library). The freshener runs the OAuth refresh grant from those two
# ``di_*`` fields and returns a rotated pair, which we fold back into the blob.
_TOKEN_FILE = "garmin_tokens.json"


def extract_di(blob: str) -> dict:
    """The ``{di_client_id, di_refresh_token}`` the refresh grant runs on. Raises if absent."""
    inner = json.loads(json.loads(blob)[_TOKEN_FILE])
    if not inner.get("di_client_id") or not inner.get("di_refresh_token"):
        raise ValueError("token blob is missing di_client_id / di_refresh_token")
    return {"di_client_id": inner["di_client_id"], "di_refresh_token": inner["di_refresh_token"]}


def make_di_blob(*, di_token: str, di_refresh_token: str, di_client_id: str) -> str:
    """Build a token blob from a rotated DI triple (the freshener's grant output)."""
    inner = {"di_token": di_token, "di_refresh_token": di_refresh_token, "di_client_id": di_client_id}
    return json.dumps({_TOKEN_FILE: json.dumps(inner)})
