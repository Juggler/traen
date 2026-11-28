"""The paired-replay tool: a live run's samples recorded once, read again for free.

No model runs: the "live" samples are scripted, recorded through the tool, and
replayed with the model gone. Synthetic text and numbers only.
"""

from __future__ import annotations

import json

import pytest

from scripts.eval import swim_parse as swim_eval
from scripts.eval import swim_parse_replay as replay
from traen.analytics import swim_report_gate
from traen.llm import swim_parse

TEXT = "lots of 25s flat out, roughly 18 sec each, easy swimming for the rest, a few breaks. 1800 m, 60 min total"


def _payload(word: str) -> dict:
    """One sample's transcription, the count's word as given."""
    common = {"rounds": 1, "reps": 1, "rep_seconds_each": [], "send_off_seconds": 0, "rest_seconds": -1,
              "stroke": "free", "equipment": [], "intensity_scope": "set"}
    return {
        "pool_length_m": 25, "total_minutes": 60, "total_distance_m": 1800, "breaks": True, "flags": [],
        "sets": [
            {**common, "label": "lots of 25s flat out, roughly 18 sec each", "intent": "work", "count_word": word,
             "rep_distance_m": 25, "rep_seconds": 18, "intensity": ["sprint"],
             "stated": ["rep_distance_m", "rep_seconds", "intensity"]},
            {**common, "label": "easy swimming for the rest", "intent": "recovery", "count_word": "none",
             "rep_distance_m": 0, "rep_seconds": 0, "intensity": ["easy"], "stated": ["intensity"]},
        ],
    }


@pytest.fixture
def corpus(tmp_path):
    folder = tmp_path / "corpus"
    folder.mkdir()
    case = {"css_seconds_per_100m": 120.0, "text": TEXT, "expected": {"total_distance_m": 1800}}
    (folder / "vague.json").write_text(json.dumps(case), encoding="utf-8")
    return folder


@pytest.fixture
def originals(monkeypatch):
    """The tool patches module attributes in place; every one is put back after the
    test, and before each replay, so one reading never leaks into the next."""
    saved = {
        (module, name): getattr(module, name)
        for module, name in ((swim_parse, "_one_sample"), (swim_parse, "_classification"),
                             (swim_eval, "_run_one"), (swim_report_gate, "set_to_agreement_form"))
    }
    for (module, name), value in saved.items():
        monkeypatch.setattr(module, name, value)
    return saved


async def _record(tmp_path, corpus, monkeypatch, words: list[str]):
    """A "live" run whose samples are scripted, through the recorder."""
    answers = iter(words)

    async def _live(prompt, *, subject, model_ref, client=None):
        return swim_parse.ParsedSwimReport.model_validate(_payload(next(answers)))

    monkeypatch.setattr(swim_parse, "_one_sample", _live)
    samples = tmp_path / "samples.jsonl"
    replay.install_recorder(samples)
    out = tmp_path / "recorded.json"
    assert await swim_eval.run(None, "eval@local", False, samples=3, corpus=corpus, out=out) == 0
    return samples, json.loads(out.read_text(encoding="utf-8"))[0]


async def _replay(tmp_path, corpus, monkeypatch, originals, samples, variant=None):
    async def _gone(*args, **kwargs):
        raise AssertionError("a replay must not reach the model")

    for (module, name), value in originals.items():
        monkeypatch.setattr(module, name, value)
    monkeypatch.setattr(swim_parse, "_one_sample", _gone)
    replay.install_replayer(samples, variant)
    out = tmp_path / f"replayed-{variant}.json"
    assert await swim_eval.run(None, "eval@local", False, samples=3, corpus=corpus, out=out) == 0
    return json.loads(out.read_text(encoding="utf-8"))[0]


def _reading(row: dict) -> tuple:
    report = row["report"]
    return (row["canonical"], row["clean"], row["flags"], report["sets"], report["parser"]["agreement"])


@pytest.mark.anyio
async def test_a_recorded_run_replays_to_the_same_reading(tmp_path, corpus, monkeypatch, originals):
    samples, recorded = await _record(tmp_path, corpus, monkeypatch, ["many", "many", "many"])
    rows = [json.loads(line) for line in samples.read_text(encoding="utf-8").splitlines()]
    keys = [(r["case"], r["repeat"], r["position"]) for r in rows]
    assert keys == [("vague", 1, 0), ("vague", 1, 1), ("vague", 1, 2)]
    replayed = await _replay(tmp_path, corpus, monkeypatch, originals, samples)
    assert _reading(replayed) == _reading(recorded)


@pytest.mark.anyio
async def test_a_variant_reads_the_same_samples_under_a_candidate_rule(tmp_path, corpus, monkeypatch, originals):
    """Three reads of "lots of" — some, many, many. As built the word is not
    voted on, so the first sample's word is kept; voted, the majority's is; in
    the agreement form, the split becomes a question."""
    samples, _ = await _record(tmp_path, corpus, monkeypatch, ["some", "many", "many"])
    as_built = await _replay(tmp_path, corpus, monkeypatch, originals, samples)
    voted = await _replay(tmp_path, corpus, monkeypatch, originals, samples, "vote")
    compared = await _replay(tmp_path, corpus, monkeypatch, originals, samples, "agreement")
    assert as_built["report"]["sets"][0]["reps"] == 8
    assert voted["report"]["sets"][0]["reps"] == 16
    assert compared["clean"] is False
    assert any(flag.startswith("SAMPLES_DISAGREED") for flag in compared["flags"])


@pytest.mark.anyio
async def test_a_sample_with_no_record_is_a_failed_run_not_a_model_call(tmp_path, corpus, monkeypatch, originals):
    samples = tmp_path / "empty.jsonl"
    samples.write_text("", encoding="utf-8")

    async def _gone(*args, **kwargs):
        raise AssertionError("a replay must not reach the model")

    monkeypatch.setattr(swim_parse, "_one_sample", _gone)
    replay.install_replayer(samples)
    out = tmp_path / "out.json"
    assert await swim_eval.run(None, "eval@local", False, samples=1, corpus=corpus, out=out) == 1
    (row,) = json.loads(out.read_text(encoding="utf-8"))
    assert row["ok"] is False
