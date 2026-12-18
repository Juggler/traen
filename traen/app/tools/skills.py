"""The served document as a tool — the Structured Authoring Contract.

``/mcp`` publishes tools only (no resources, no prompts), so the one document the plan
writes are held to reaches the athlete's Claude as a read. No athlete data is involved,
but calls are gated to the provisioned circle like the whole surface.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from traen.app.tools.entry import athlete_scope

# repo root: traen/app/tools/skills.py -> parents[3]
_REPO_ROOT = Path(__file__).resolve().parents[3]
_CONTRACT = _REPO_ROOT / "docs" / "mcp" / "authoring-contract.md"


@lru_cache(maxsize=1)
def _contract_text() -> str:
    return _CONTRACT.read_text(encoding="utf-8")


# The one document traen serves: the session contract `put_sessions` enforces, each plan item
# kind's format `put_plan_items` takes ("Plan items"), the draft `plan_audit` and
# `training_forecast` read, the strength-set format `log_activity` takes.
# It carries no coaching doctrine.
def read_authoring_contract() -> dict:
    """The Structured Authoring Contract, both formats: the session YAML put_sessions takes
    (vocabularies, intensity targets; a fixed number lives in a structured field, never a
    description) and each plan item kind's YAML put_plan_items takes, with the measures an item may
    name. Also the draft plan_audit reads and log_activity's strength-set format. Read it before
    your first write of either."""
    with athlete_scope():
        return {"text": _contract_text()}
