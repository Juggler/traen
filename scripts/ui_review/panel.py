"""Ask blind Claude reviewers the UI review's questions about screen pictures (wiki/ui-ux.md,
"Reviewing a screen").

    python scripts/ui_review/panel.py diagnose OUT today.png [--runs 3]
    python scripts/ui_review/panel.py compare OUT now.png b.png c.png --tasks "What is today's training?" ...

Each run is a fresh `claude -p` in an empty folder outside the repository, so no project instructions,
memory or earlier answer reaches it: it sees the questionnaire from `questions.md` and the pictures, and
reads the pictures with its Read tool. `compare` gives each run its own random order of letters, so a
place in the row favours no version, and records which file each letter was. Every answer is written
to OUT as `<kind>-claude-<n>.json` (the parsed answer, or the raw text when it is not JSON), and the
exact prompt as `<kind>-prompt.md`, the brief for the reviewers of other vendors who see the same
pictures. Pictures of production hold the athlete's text: only Claude reviewers get those.

The runs use the session's own Claude Code sign-in: no key, no ledger row. Tallying is the reviewer's
work, not this script's (the page says how agreement is read).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import string
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "questions.md"
DEFAULT_MODEL = "claude-opus-5-5"


def questionnaire(kind: str) -> str:
    """The text under `## Diagnose` or `## Compare` in questions.md, down to the next heading."""
    text = QUESTIONS.read_text(encoding="utf-8")
    match = re.search(rf"^## {kind.title()}\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)
    if not match:
        raise SystemExit(f"questions.md has no '## {kind.title()}' section")
    return match.group(1).strip()


def prompt(kind: str, names: list[str], tasks: list[str]) -> str:
    body = questionnaire(kind)
    if kind == "compare":
        body = body.replace("{tasks}", "\n".join(f"- {t}" for t in tasks))
    where = ", ".join(f"./{n}" for n in names)
    return f"{body}\n\nThe pictures are {where} in the current folder: read each with the Read tool before answering."


def parse(text: str) -> dict | str:
    """The answer's JSON object, or the raw text when there is none."""
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            pass
    return text


def one_run(kind: str, pictures: dict[str, Path], tasks: list[str], model: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="ui-panel-") as tmp:
        for name, source in pictures.items():
            shutil.copyfile(source, Path(tmp) / name)
        result = subprocess.run(
            ["claude", "-p", prompt(kind, list(pictures), tasks), "--model", model, "--allowedTools", "Read"],
            cwd=tmp, capture_output=True, text=True, timeout=900, check=False,
        )
    return {"answer": parse(result.stdout), "exit": result.returncode, "stderr": result.stderr[-500:]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("kind", choices=("diagnose", "compare"))
    parser.add_argument("out", type=Path)
    parser.add_argument("pictures", nargs="+", type=Path)
    parser.add_argument("--tasks", nargs="*", default=[], help="compare: what the screen's person comes for")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args(argv)
    if args.kind == "diagnose" and len(args.pictures) != 1:
        raise SystemExit("diagnose takes one picture")
    if args.kind == "compare" and (len(args.pictures) < 2 or not args.tasks):
        raise SystemExit("compare takes two or more pictures and --tasks")
    args.out.mkdir(parents=True, exist_ok=True)

    plans = []
    for n in range(1, args.runs + 1):
        if args.kind == "diagnose":
            plans.append({"screen.png": args.pictures[0]})
        else:
            order = random.sample(args.pictures, len(args.pictures))
            plans.append({f"{letter}.png": p for letter, p in zip(string.ascii_uppercase, order, strict=False)})
    (args.out / f"{args.kind}-prompt.md").write_text(prompt(args.kind, list(plans[0]), args.tasks) + "\n",
                                                     encoding="utf-8")
    with ThreadPoolExecutor(max_workers=args.runs) as pool:
        results = list(pool.map(lambda plan: one_run(args.kind, plan, args.tasks, args.model), plans))
    for n, (plan, result) in enumerate(zip(plans, results, strict=True), start=1):
        result["pictures"] = {name.removesuffix(".png"): str(p) for name, p in plan.items()}
        result["model"] = args.model
        path = args.out / f"{args.kind}-claude-{n}.json"
        path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        print(path, "ok" if isinstance(result["answer"], dict) else "NOT JSON")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
