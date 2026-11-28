"""`python -m scripts.productmap check | build [--out PATH]`, run from the repository root."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from scripts.productmap.build import build_map
from scripts.productmap.check import load_map

REPO = Path(__file__).resolve().parents[2]
TREE = Path("wiki") / "product"
DEFAULT_OUT = TREE / "_build" / "map.html"


def _say(line: str) -> None:
    """One line out; a console that cannot encode a character gets it replaced, never a crash."""
    try:
        sys.stdout.write(line + "\n")
    except UnicodeEncodeError:
        sys.stdout.write(line.encode("ascii", "replace").decode("ascii") + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.productmap", description="The product wiki's tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="check every page; errors exit 1, warnings alone exit 0")
    build = commands.add_parser("build", help="write the self-contained viewer, map.html")
    build.add_argument("--out", type=Path, default=None, help=f"where to write it (default: {DEFAULT_OUT.as_posix()})")
    for command in commands.choices.values():
        command.add_argument("--root", type=Path, default=REPO, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)

    from scripts.harness import gate  # the check IDs a verified: line may name

    root = args.root
    tree = root / TREE
    check_ids = set(gate.CHECKS)
    if args.command == "check":
        report = load_map(root, tree, check_ids)
        for problem in report.problems:
            _say(problem.render())
        _say(report.summary_line())
        return 1 if report.errors else 0

    out = args.out if args.out is not None else root / DEFAULT_OUT
    started = time.perf_counter()
    report = build_map(root, tree, check_ids, out)
    if report.errors:
        for problem in report.errors:
            _say(problem.render())
        n = len(report.errors)
        _say(f"refusing to build: {n} error{'s' * (n != 1)}; fix them first (python -m scripts.productmap check)")
        return 1
    elapsed = time.perf_counter() - started
    _say(f"wrote {out} ({out.stat().st_size:,} bytes, {len(report.pages)} pages) in {elapsed * 1000:.0f} ms")
    _say(report.summary_line())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
