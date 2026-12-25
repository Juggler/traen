"""Check captured production telemetry against the canonical budget, `budget.md` beside this file.

No network or database access. Cold/warm classification belongs to the capture
procedure, not a guess from response time. This is an operational check, never a
wall-clock assertion in the repo test gate.

A cell of the canonical table may read `deferred` instead of a number. That means
the owner has **accepted the measured cost** for that window, not that the route
met a target: such a cell reports `DEFER`, never `PASS`. Deferral suspends the
duration comparison and nothing else — the window must still cover the route, and
its samples must still be 2xx, or the row fails as it always did. `DEFERRALS`
below is the closed list of the cells actually ruled on, so a deferral cannot be
slipped into the table to turn a red check green — which is what milestone 001's
prohibited approach 7 exists to prevent.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

#: The canonical table, beside this script, which says what its cells mean.
BUDGET_TABLE = Path(__file__).resolve().with_name("budget.md")
ROUTES = {
    ("GET", "/api/today"), ("GET", "/api/snapshot"),
    ("GET", "/api/state"), ("POST", "/api/seen"),
    ("GET", "/api/plan/sessions/{session_id}"), ("GET", "/api/plan/weeks"), ("GET", "/api/plan/grid"),
    ("GET", "/api/activity/{key}"), ("GET", "/api/plan"), ("GET", "/api/memory"),
}
# The deferred cells, each with the ruling that deferred it. Recorded here as
# well as in the table because the table alone cannot say who decided: a
# deferral is an owner decision on acceptance, and an agent may not invent one.
# Re-instating a budget is a one-line table edit; adding a deferral is not.
DEFERRALS = {
    ("GET", "/api/snapshot", "warm"): "owner ruling 2026-09-06, issue #293",
}
ANSI = re.compile(r"\x1b\[[0-9;]*m")
FIELDS = re.compile(
    r'''(?:^|\s)(method|route|status|duration_ms|db_queries|db_ms|response_bytes|'''
    r'''(?:today|session|calendar|grid|snapshot|activity|plan|memory)_build_(?:ms|count))=('.*?'|".*?"|\S+)'''
)


class Budget(BaseModel):
    """One row of the canonical table. A ``None`` limit is a deferred cell."""

    model_config = ConfigDict(extra="forbid")
    method: str
    route: str
    warm_ms: int | None = Field(default=None, gt=0)
    cold_ms: int | None = Field(default=None, gt=0)

    def limit_ms(self, *, cold: bool) -> int | None:
        return self.cold_ms if cold else self.warm_ms


class RequestSample(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    method: str
    route: str
    status: int = Field(ge=100, le=599)
    duration_ms: float = Field(ge=0)
    db_queries: int = Field(ge=0)
    db_ms: float = Field(ge=0)
    # Optional because old captures genuinely did not measure these quantities.
    # A missing measurement must not become a zero. Fixed field names prevent
    # arbitrary labels (or athlete data) from entering retained captures.
    response_bytes: int | None = Field(default=None, ge=0)
    today_build_ms: float | None = Field(default=None, ge=0)
    today_build_count: int | None = Field(default=None, ge=0)
    session_build_ms: float | None = Field(default=None, ge=0)
    session_build_count: int | None = Field(default=None, ge=0)
    calendar_build_ms: float | None = Field(default=None, ge=0)
    calendar_build_count: int | None = Field(default=None, ge=0)
    grid_build_ms: float | None = Field(default=None, ge=0)
    grid_build_count: int | None = Field(default=None, ge=0)
    snapshot_build_ms: float | None = Field(default=None, ge=0)
    snapshot_build_count: int | None = Field(default=None, ge=0)
    activity_build_ms: float | None = Field(default=None, ge=0)
    activity_build_count: int | None = Field(default=None, ge=0)
    plan_build_ms: float | None = Field(default=None, ge=0)
    plan_build_count: int | None = Field(default=None, ge=0)
    memory_build_ms: float | None = Field(default=None, ge=0)
    memory_build_count: int | None = Field(default=None, ge=0)


def read_budgets(path: Path = BUDGET_TABLE) -> list[Budget]:
    rows = re.findall(
        r"^\| `(GET|POST) (/api/[\w/{}-]+)` \| (\d+|deferred) \| (\d+|deferred) \|$",
        path.read_text(encoding="utf-8"), re.MULTILINE,
    )
    budgets = [
        Budget(
            method=m, route=r,
            warm_ms=None if w == "deferred" else int(w),
            cold_ms=None if c == "deferred" else int(c),
        )
        for m, r, w, c in rows
    ]
    if len(budgets) != len(ROUTES) or {(b.method, b.route) for b in budgets} != ROUTES:
        raise ValueError("Canonical budget table is missing, duplicated, or malformed")
    for budget in budgets:
        for window in ("warm", "cold"):
            deferred = budget.limit_ms(cold=window == "cold") is None
            if deferred and (budget.method, budget.route, window) not in DEFERRALS:
                raise ValueError("A budget cell is deferred that no recorded ruling defers")
    return budgets


def parse_sample(line: str) -> RequestSample | None:
    line = ANSI.sub("", line.strip())
    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        payload = {key: value.strip("\"'") for key, value in FIELDS.findall(line)}
    if not isinstance(payload, dict):
        return None
    # A JSON log capture wraps the application's log in a message field.
    if isinstance(payload.get("message"), str):
        return parse_sample(payload["message"])
    if payload.get("route") not in {route for _, route in ROUTES}:
        return None
    try:
        return RequestSample.model_validate(payload)
    except ValidationError:
        # ValidationError includes input values; never print raw log contents.
        raise ValueError("Malformed telemetry for a budgeted route") from None


def check_window(
    lines: list[str], budgets: list[Budget], *, cold: bool, min_samples: int = 1,
) -> tuple[list[str], bool]:
    if min_samples < 1:
        raise ValueError("At least one sample per endpoint is required")
    samples: list[RequestSample] = []
    report: list[str] = []
    passed = True
    for number, line in enumerate(lines, 1):
        try:
            sample = parse_sample(line)
        except ValueError:
            report.append(f"FAIL malformed telemetry at line {number}")
            passed = False
            continue
        if sample is not None:
            samples.append(sample)
    for budget in budgets:
        matching = [s for s in samples if (s.method, s.route) == (budget.method, budget.route)]
        limit = budget.limit_ms(cold=cold)
        maximum = max((s.duration_ms for s in matching), default=None)
        if limit is None:
            # Deferral suspends the duration comparison and nothing else. The
            # window must still cover the route with sound samples, or the
            # accepted cost would also silence the coverage gap and any 5xx.
            ruling = DEFERRALS[(budget.method, budget.route, "cold" if cold else "warm")]
            sound = len(matching) >= min_samples and all(
                200 <= s.status < 300 for s in matching
            )
            passed &= sound
            report.append(
                f"{'DEFER' if sound else 'FAIL'} {budget.method} {budget.route}: "
                f"n={len(matching)}, max_ms={maximum}, budget deferred ({ruling})"
                + (" — accepted, not met" if sound else " but the window has no sound sample")
            )
            continue
        ok = len(matching) >= min_samples and all(
            200 <= s.status < 300 and s.duration_ms <= limit for s in matching
        )
        passed &= ok
        report.append(
            f"{'PASS' if ok else 'FAIL'} {budget.method} {budget.route}: "
            f"n={len(matching)}, max_ms={maximum}, budget_ms={limit}"
        )
    return report, passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cold", type=Path, required=True)
    parser.add_argument("--warm", type=Path, required=True)
    parser.add_argument("--min-samples", type=int, default=1)
    parser.add_argument(
        "--route", action="append", choices=sorted({route for _, route in ROUTES}),
        help="Check only this route template (repeatable); omitted checks all budgeted routes.",
    )
    args = parser.parse_args()
    try:
        budgets = read_budgets()
        if args.route:
            budgets = [b for b in budgets if b.route in args.route]
            print("SCOPED CHECK: " + ", ".join(sorted(args.route)))
        passed = True
        for name, path in (("cold", args.cold), ("warm", args.warm)):
            report, ok = check_window(
                path.read_text(encoding="utf-8-sig").splitlines(), budgets,
                cold=name == "cold", min_samples=args.min_samples,
            )
            print(name.upper())
            print("\n".join(report))
            passed &= ok
        return 0 if passed else 1
    except (OSError, ValueError):
        print("FAIL could not read valid capture files or the canonical budget")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
