"""The app image's Dockerfile, read as text (WP41, F72 and O13b).

The image is what production runs: the Serverless Container (`traen serve`) and both Scaleway
Jobs (`sh /app/cron/run.sh sync`, the migrate Job). Nothing at runtime writes under `/app`, so the
final stage drops root before its `CMD`; and it sets no setting for a tool the image never runs.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _final_stage() -> list[str]:
    """The instructions of the last stage, continuation lines joined, comments dropped."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    logical = re.sub(r"\\\n", " ", text)
    lines = [line.strip() for line in logical.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    last_from = max(i for i, line in enumerate(lines) if line.upper().startswith("FROM "))
    return lines[last_from:]


def test_the_image_runs_as_a_non_root_user():
    stage = _final_stage()
    users = [i for i, line in enumerate(stage) if line.upper().startswith("USER ")]
    cmd = next(i for i, line in enumerate(stage) if line.upper().startswith("CMD "))
    assert users, "the app stage sets no USER: the container runs as root"
    user = stage[users[-1]].split()[1].split(":")[0]
    assert user not in ("root", "0"), stage[users[-1]]
    assert users[-1] < cmd, "USER must come before CMD, or CMD runs as root"
    assert any(re.search(rf"useradd\b.*--create-home\b.*\b{re.escape(user)}\b", line) for line in stage), (
        f"the user {user!r} is not created with a home in the app stage"
    )


def test_the_image_sets_no_pip_settings():
    """No `pip` runs in the image (both installs are `uv sync`), so a PIP_* setting is read by nothing."""
    assert not [line for line in _final_stage() if "PIP_" in line]
