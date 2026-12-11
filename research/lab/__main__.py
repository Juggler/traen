"""`python -m research.lab`: the lab's command line. Run from the repository's root, in either environment.

  new SLUG --lens L --topic T --data TIERS [--question Q]   start an investigation folder
  register ID [--file prereg.md]                            freeze a preregistration in the ledger
  confirm ID --name NAME [--prereg FILE] [--rerun REASON] -- COMMAND...
                                                            run one confirmatory analysis under a frozen prereg
  redact ID --file F --replace OLD NEW [--replace ...]      take text git must not show out of a file, frozen or not
  private [ID]                                              print (and make) the private folder
  status                                                    investigations, findings and the lab's diversity
  check                                                     the lab's rules (what the repository's gate runs)

What each rule is and why: `notebook`'s docstring; how the lab uses them: research/README.md.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import subprocess
import sys
from collections import Counter

from research.lab import notebook as nb


def _cmd_new(args: argparse.Namespace) -> int:
    folder = nb.new_investigation(args.slug, lens=args.lens, topic=args.topic, question=args.question or "",
                                  data=args.data)
    print(folder.relative_to(nb.ROOT).as_posix())
    return 0


def _cmd_register(args: argparse.Namespace) -> int:
    folder = nb.resolve_investigation(args.investigation)
    digest = nb.register(folder, args.file)
    print(f"{folder.name}/{args.file} frozen: sha256 {digest[:16]}…")
    return 0


def _cmd_confirm(args: argparse.Namespace) -> int:
    command = args.command
    if not command:
        raise nb.LabError("name the command after --")
    folder = nb.resolve_investigation(args.investigation)
    prereg = nb.registered_prereg(folder, args.prereg)
    earlier = nb.earlier_confirms(folder, args.name)
    if earlier and not args.rerun:
        raise nb.LabError(f"{folder.name}: the confirmatory analysis {args.name!r} already ran (ledger line "
                          f"{earlier[-1]['_line']}); the held-out data have been seen. A rerun states why: --rerun "
                          "'<reason>' (a bug fix in the frozen procedure, never a luckier result)")
    root = nb.private_root()
    private = root / folder.name
    private.mkdir(parents=True, exist_ok=True)
    log = private / f"confirm-{args.name}-{nb.now_utc().replace(':', '')}.log"
    env = {**os.environ, "LAB_INVESTIGATION": folder.name, "LAB_PRIVATE": str(private), "LAB_RUN": "confirm"}
    completed = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    log.write_bytes(completed.stdout)
    sys.stdout.write(completed.stdout.decode("utf-8", errors="replace"))
    nb.append_ledger({
        "event": "confirm", "investigation": folder.name, "name": args.name, "prereg": args.prereg,
        "prereg_sha256": prereg, "command": nb.public_command(command, root), "exit": completed.returncode,
        "log_sha256": hashlib.sha256(completed.stdout).hexdigest(), "rerun_reason": args.rerun,
    })
    print(f"\nconfirm {args.name!r}: exit {completed.returncode}; output kept privately at {log}")
    return completed.returncode


def _cmd_redact(args: argparse.Namespace) -> int:
    folder = nb.resolve_investigation(args.investigation)
    before, after = nb.redact(folder, args.file, [tuple(pair) for pair in args.replace])
    print(f"{folder.name}/{args.file} redacted: sha256 {before[:16]}… → {after[:16]}…; the original is kept in "
          f"{nb.private_root() / folder.name / 'redacted'}")
    return 0


def _cmd_private(args: argparse.Namespace) -> int:
    folder = nb.private_root()
    if args.investigation:
        folder = folder / nb.resolve_investigation(args.investigation).name
    folder.mkdir(parents=True, exist_ok=True)
    print(folder)
    return 0


def _entropy_bits(counts: Counter) -> float:
    total = sum(counts.values())
    return -sum(c / total * math.log2(c / total) for c in counts.values() if c) if total else 0.0


def _cmd_status(_args: argparse.Namespace) -> int:
    rows = list(nb.iter_investigations())
    ledger = nb.read_ledger()
    confirms = Counter(e["investigation"] for e in ledger if e.get("event") == "confirm")
    frozen = {e["investigation"] for e in ledger if e.get("event") == "prereg"}
    if not rows:
        print("no investigations yet")
    for folder, fields in rows:
        f = fields or {}
        marks = [f.get("status", "?"), f"lens {f.get('lens', '?')}", f"topic {f.get('topic', '?')}"]
        marks.append("prereg frozen" if folder.name in frozen else "no prereg")
        if confirms[folder.name]:
            marks.append(f"{confirms[folder.name]} confirmatory run(s)")
        if (folder / "review.md").is_file():
            marks.append("reviewed")
        print(f"{folder.name}: {'; '.join(marks)}")
    lenses = Counter((f or {}).get("lens", "?") for _, f in rows)
    topics = Counter((f or {}).get("topic", "?") for _, f in rows)
    statuses = Counter((f or {}).get("status", "?") for _, f in rows)
    if rows:
        print(f"\nstatus: {dict(statuses)}")
        # Entropy of where effort went (W2S, 2026: undirected researchers collapsed onto one method family).
        print(f"lenses: {dict(lenses)} — {_entropy_bits(lenses):.2f} bits of {math.log2(max(len(lenses), 1)):.2f}")
        print(f"topics: {dict(topics)} — {_entropy_bits(topics):.2f} bits of {math.log2(max(len(topics), 1)):.2f}")
    offences = nb.check_all()
    if offences:
        print(f"\n{len(offences)} rule(s) broken; `python -m research.lab check` lists them")
    return 0


def _cmd_check(_args: argparse.Namespace) -> int:
    offences = nb.check_all()
    for line in offences:
        print(line)
    print("research lab: rules hold" if not offences else f"research lab: {len(offences)} offence(s)")
    return 1 if offences else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m research.lab", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new", help="start an investigation folder")
    p.add_argument("slug")
    p.add_argument("--lens", required=True, help="research/lenses.md")
    p.add_argument("--topic", required=True, help="a short topic word, e.g. efficiency, load, representation")
    p.add_argument("--data", required=True, help=f"comma list of {', '.join(nb.DATA_TIERS)}")
    p.add_argument("--question", default="", help="the directed question, if any")
    p.set_defaults(run=_cmd_new)
    p = sub.add_parser("register", help="freeze a preregistration")
    p.add_argument("investigation")
    p.add_argument("--file", default="prereg.md")
    p.set_defaults(run=_cmd_register)
    p = sub.add_parser("confirm", help="run one confirmatory analysis under a frozen prereg")
    p.add_argument("investigation")
    p.add_argument("--name", required=True, help="the analysis's name in the prereg, e.g. primary")
    p.add_argument("--prereg", default="prereg.md")
    p.add_argument("--rerun", default=None, help="why a confirmatory analysis that already ran runs again")
    p.set_defaults(run=_cmd_confirm)
    p = sub.add_parser("redact", help="take text the repository must not show out of an investigation's file")
    p.add_argument("investigation")
    p.add_argument("--file", default="prereg.md", help="the file, relative to the investigation's folder")
    p.add_argument("--replace", nargs=2, action="append", required=True, metavar=("OLD", "NEW"),
                   help="replace every OLD with NEW; repeat for more")
    p.set_defaults(run=_cmd_redact)
    p = sub.add_parser("private", help="print (and make) the private folder")
    p.add_argument("investigation", nargs="?")
    p.set_defaults(run=_cmd_private)
    sub.add_parser("status", help="investigations, findings and diversity").set_defaults(run=_cmd_status)
    sub.add_parser("check", help="the lab's rules").set_defaults(run=_cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Everything after the first `--` is the confirmatory command, never the lab's own options.
    split = argv.index("--") if "--" in argv else len(argv)
    args = _parser().parse_args(argv[:split])
    args.command = argv[split + 1:]
    try:
        return args.run(args)
    except nb.LabError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
