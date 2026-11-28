"""Durable ids for plan entities.

`new_session_id()` mints a short stable session id ('s_' + 10 hex). The season plan's
entities (races, targets, legs, injuries, availability windows) keep the ids stored with
them; no code here writes the season plan any more (WP29 step 6c).
"""
from __future__ import annotations

import secrets

_ID_PREFIX = "s_"


def new_session_id() -> str:
    """A short, durable session id: 's_' + 10 lowercase hex chars."""
    return f"{_ID_PREFIX}{secrets.token_hex(5)}"
