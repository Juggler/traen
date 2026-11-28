"""Reduce a raw production log capture to the retainable measurement lines.

`operations.md` says to retain only sanitized measurements,
because a raw log capture carries personal data — a client IP on every
request line, and request paths that name a thread or an activity. That rule
had no tool, so every capture was redacted by hand and the redaction could not
be re-checked. This is that step, written down once.

It emits ONLY the fields the budget checker reads, plus the log line's own
timestamp so a window can be bounded and ordered afterwards. Anything else on
the line — `client_ip`, `request_id`, `path` — is dropped by construction: the
output is built from :class:`RequestSample`, never by editing the input line.

Parsing and the route set come from :mod:`check_request_budget`, so a capture
that sanitizes cannot fail to parse in the checker afterwards.

It also reports which budgeted routes the window is MISSING. A capture is only
worth retaining if it covers the routes it claims to, and an absent sample is
the failure that has twice been noticed only after the window was gone.

    python scripts/perf/sanitize_capture.py raw.log > cold.jsonl

No network, no database, no clock: the input file is the whole world.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.perf.check_request_budget import ROUTES, RequestSample, parse_sample  # noqa: E402

# A log capture prefixes each line with the log's own UTC timestamp. Second
# precision on the console stream, nanosecond in the JSON envelope; both are
# ISO-8601 and neither identifies anybody.
TIMESTAMP = re.compile(r"(?<![\d:])(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)")


def sanitize(lines: list[str]) -> tuple[list[str], set[tuple[str, str]]]:
    """Return the retainable JSON lines, and the budgeted routes they cover.

    Raises ``ValueError`` on a malformed sample for a budgeted route — exactly
    where the checker would fail, so a capture cannot be quietly half-saved.
    """
    kept: list[str] = []
    covered: set[tuple[str, str]] = set()
    for line in lines:
        sample = parse_sample(line)
        if sample is None:
            continue
        covered.add((sample.method, sample.route))
        kept.append(json.dumps(_row(line, sample)))
    return kept, covered


def _row(line: str, sample: RequestSample) -> dict:
    """One retainable row: the checker's fields, plus the capture timestamp.

    Built from the validated sample, so a field nobody listed here cannot ride
    along from the source line.
    """
    stamp = TIMESTAMP.search(line)
    row = sample.model_dump(exclude_none=True)
    return {"captured_timestamp": stamp.group(1), **row} if stamp else row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="raw log capture to sanitize")
    args = parser.parse_args()
    try:
        lines = args.capture.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        kept, covered = sanitize(lines)
    except (OSError, ValueError):
        print("FAIL could not read a valid capture", file=sys.stderr)
        return 2
    print("\n".join(kept))
    missing = sorted(f"{method} {route}" for method, route in ROUTES - covered)
    print(f"kept {len(kept)} measurements", file=sys.stderr)
    if missing:
        # Not an error: a window may legitimately cover one route. It is the
        # operator's signal that the checker will report n=0 for these.
        print(f"window has no sample for: {', '.join(missing)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
