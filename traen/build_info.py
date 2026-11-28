"""Which build is running: the commit a prediction record names as its issuer (session
stimulus W2c).

The adapters (the tools, the CLI, the eval seed) read it here and hand it to the anchor
reader (``zones_view.anchor_reader(engine, build=...)``); the domain core never reads
settings itself (``core-purity``).
"""

from __future__ import annotations

import functools
import subprocess
from pathlib import Path

from traen.config import get_settings

#: What a record says when no commit can be named.
UNKNOWN_BUILD = "unknown"

_REPO_ROOT = Path(__file__).resolve().parents[1]


@functools.lru_cache(maxsize=1)
def build_commit() -> str:
    """The commit of the running build: the ``BUILD_COMMIT`` setting the image is built
    with (the deploy passes the pushed commit), else the checkout's ``HEAD``, else
    ``unknown``. Read once per process."""
    configured = (get_settings().build_commit or "").strip()
    if configured:
        return configured
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=_REPO_ROOT, capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN_BUILD
    head = out.stdout.strip()
    return head if out.returncode == 0 and head else UNKNOWN_BUILD
