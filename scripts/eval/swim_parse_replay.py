"""Record a live swim-parse eval's samples once, then replay them for free.

A change to how samples are compared or voted on (``llm/swim_parse.py``) is
judged on the same samples, read both ways: the paired replay
(``wiki/data-pipeline.md``, "Swim reports").
``record`` runs the live eval (``scripts/eval/swim_parse.py``, billable) and writes
every raw sample the model returned, keyed by case, repeat and position; ``replay``
runs the eval again with the model replaced by those records, so every reading
under test sees the same samples and nothing is spent.

    uv run python scripts/eval/swim_parse_replay.py record samples.jsonl -- --repeat 3
    uv run python scripts/eval/swim_parse_replay.py replay samples.jsonl -- --repeat 3
    uv run python scripts/eval/swim_parse_replay.py replay samples.jsonl --variant vote -- --repeat 3

Everything after ``--`` goes to the eval unchanged. A replay must ask for the
cases and repeats the recording made; a sample it has no record for counts as a
transport failure, which the eval reports as a failed run.

``--variant`` reads the same samples under a candidate rule without editing the
code: ``vote`` adds a set's ``count_word`` to the voted classification, and
``agreement`` adds it to the agreement form. With neither, the replay reads them
as the code does. Records are validated by this tree's ``ParsedSwimReport``, so
they replay on the tree that recorded them (or one with the same schema).
"""

from __future__ import annotations

import argparse
import contextvars
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.eval import swim_parse as swim_eval  # noqa: E402
from traen.analytics import swim_report_gate  # noqa: E402
from traen.db.errors import safe_text  # noqa: E402
from traen.llm import swim_parse  # noqa: E402

#: The (case, repeat) the running eval task is parsing; set around each run.
_CASE: contextvars.ContextVar[tuple[str, int]] = contextvars.ContextVar("swim_replay_case")

#: The errors a sample can end in, by name, as the parse classifies them: a
#: refusal or a reply the schema refused is a lost vote the model is responsible
#: for, a cut-off reply is the budget's, and anything else the transport's.
_ERRORS: dict[str, type[Exception]] = {
    "SwimParseTruncatedError": swim_parse.SwimParseTruncatedError,
    "SwimParseError": swim_parse.SwimParseError,
    "ValidationError": swim_parse.SwimParseError,
}


class _Positions:
    """The next sample position of each (case, repeat). Taken when a sample is
    asked for, which is the order the parse creates them in: the first alone,
    then the rest in task order (``parse_swim_report``)."""

    def __init__(self) -> None:
        self._next: dict[tuple[str, int], int] = {}

    def take(self, key: tuple[str, int]) -> int:
        position = self._next.get(key, 0)
        self._next[key] = position + 1
        return position


def _keyed_runs() -> None:
    """Make every eval run say which case and repeat it is parsing."""
    run_one = swim_eval._run_one

    async def _run_one(case: dict, repeat: int, **kwargs) -> dict:
        token = _CASE.set((case["name"], repeat))
        try:
            return await run_one(case, repeat, **kwargs)
        finally:
            _CASE.reset(token)

    swim_eval._run_one = _run_one


def install_recorder(path: Path) -> None:
    """Record every sample the live model returns, or the error it ended in."""
    real = swim_parse._one_sample
    positions = _Positions()

    def _append(line: str) -> None:
        with path.open("a", encoding="utf-8") as out:  # opened per sample: no handle outlives the run
            out.write(line + "\n")

    async def _one_sample(prompt: str, *, subject: str, model_ref: str, client=None):
        case, repeat = _CASE.get()
        row = {"case": case, "repeat": repeat, "position": positions.take((case, repeat)), "model_ref": model_ref}
        try:
            parsed = await real(prompt, subject=subject, model_ref=model_ref, client=client)
        except Exception as exc:
            _append(json.dumps({**row, "error": type(exc).__name__, "message": safe_text(exc)}))
            raise
        _append(json.dumps({**row, "parsed": parsed.model_dump(mode="json")}, ensure_ascii=False))
        return parsed

    swim_parse._one_sample = _one_sample
    _keyed_runs()


def install_replayer(path: Path, variant: str | None = None) -> None:
    """Answer every sample from the records instead of the model."""
    records = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            records[(row["case"], row["repeat"], row["position"])] = row
    positions = _Positions()

    async def _one_sample(prompt: str, *, subject: str, model_ref: str, client=None):
        case, repeat = _CASE.get()
        position = positions.take((case, repeat))
        row = records.get((case, repeat, position))
        if row is None:
            raise RuntimeError(f"no recorded sample for {case} #{repeat} at position {position}")
        if "error" in row:
            raise _ERRORS.get(row["error"], RuntimeError)(row["message"])
        return swim_parse.ParsedSwimReport.model_validate(row["parsed"])

    swim_parse._one_sample = _one_sample
    _keyed_runs()
    if variant == "vote":
        _vote_on_count_words()
    elif variant == "agreement":
        _compare_count_words()
    elif variant is not None:
        raise ValueError(f"unknown variant {variant!r}")


def _vote_on_count_words() -> None:
    classification = swim_parse._classification

    def _classification(report):
        return tuple((*row, s.count_word) for row, s in zip(classification(report), report.sets, strict=True))

    swim_parse._classification = _classification


def _compare_count_words() -> None:
    form = swim_report_gate.set_to_agreement_form

    def set_to_agreement_form(s):
        line = form(s)
        return f"{line} w={s.count_word}" if s.count_word else line

    swim_report_gate.set_to_agreement_form = set_to_agreement_form


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    rest: list[str] = []
    if "--" in args:
        split = args.index("--")
        args, rest = args[:split], args[split + 1:]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("record", help="run the live eval and record every sample").add_argument("samples", type=Path)
    play = sub.add_parser("replay", help="run the eval on recorded samples")
    play.add_argument("samples", type=Path)
    play.add_argument("--variant", choices=("vote", "agreement"), default=None)
    options = parser.parse_args(args)
    if options.mode == "record":
        install_recorder(options.samples)
    else:
        install_replayer(options.samples, options.variant)
    sys.argv = [str(Path(swim_eval.__file__)), *rest]
    return swim_eval.main()


if __name__ == "__main__":
    raise SystemExit(main())
