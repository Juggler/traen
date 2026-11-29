"""The swim-parse sampling loop, on a scripted Messages client — no tokens spent.

The client is injected, so sampling, agreement scoring, bound enforcement and
escalation are all proven without a key. What the *model* does with real text is
the live eval's job (``scripts/eval/swim_parse.py``); this is the plumbing.
"""

from __future__ import annotations

import copy
import json

import pytest
from structlog.testing import capture_logs

from traen.llm.swim_parse import (
    ParsedSwimReport,
    SwimParseError,
    SwimParseTruncatedError,
    build_user_prompt,
    parse_swim_report,
)


@pytest.fixture(autouse=True)
def _anthropic_swim_parse(monkeypatch):
    """`_FakeClient` below is an AsyncAnthropic stand-in, so the parse must resolve to the
    Anthropic structured driver rather than the shipped meta: default. The two refs stay
    distinct so the escalation path is a step UP to another model rather than a retry on
    the same one, and the Anthropic structured transport disables thinking, so the shared
    effort is ``none``. The ceiling is one the non-streaming transport can send
    (``models.ANTHROPIC_NONSTREAMING_MAX_TOKENS``)."""
    monkeypatch.setenv("SWIM_PARSE_MODEL", "anthropic:claude-sonnet-5")
    monkeypatch.setenv("SWIM_PARSE_ESCALATION_MODEL", "anthropic:claude-opus-5")
    monkeypatch.setenv("SWIM_PARSE_EFFORT", "none")
    monkeypatch.setenv("SWIM_PARSE_MAX_TOKENS", "16000")


TEXT = "600m WU\n7x100m st. 2:00. Avg pace 1:21"


def _payload(rep_seconds: float = 81.0) -> dict:
    """One constrained-generation object. Note the absence of `order` — position
    decides it, so the model cannot get it wrong."""
    return {
        "pool_length_m": 25,
        "total_minutes": 30,
        "total_distance_m": 0,
        "breaks": False,
        "sets": [
            {
                "label": "600m WU", "intent": "warmup",
                "rounds": 1, "reps": 1, "count_word": "none",
                "rep_distance_m": 600, "rep_seconds": 720,
                "rep_seconds_each": [],
                "send_off_seconds": 0, "rest_seconds": -1,
                "stroke": "free", "equipment": [], "intensity": [],
                "intensity_scope": "none",
                "stated": ["rep_distance_m"],
            },
            {
                "label": "7x100m st. 2:00", "intent": "work",
                "rounds": 1, "reps": 7, "count_word": "none",
                "rep_distance_m": 100, "rep_seconds": rep_seconds,
                "rep_seconds_each": [],
                "send_off_seconds": 120, "rest_seconds": -1,
                "stroke": "free", "equipment": [], "intensity": [],
                "intensity_scope": "none",
                "stated": ["rep_distance_m", "rep_seconds", "send_off_seconds"],
            },
        ],
        "flags": [],
    }


VAGUE = (
    "lots of 25s flat out, roughly 18 sec each, easy swimming for the rest, a few breaks. "
    "1800 m, 60 min total"
)


def _vague_payload(**sprint_fields) -> dict:
    """A vague description as the model is asked to transcribe it: the count left
    to a word, the easy swimming with no distance or time, the breaks and both
    totals recorded, nothing invented. Synthetic text and numbers."""
    sprints = {
        "label": "lots of 25s flat out, roughly 18 sec each", "intent": "work",
        "rounds": 1, "reps": 1, "count_word": "many",
        "rep_distance_m": 25, "rep_seconds": 18, "rep_seconds_each": [],
        "send_off_seconds": 0, "rest_seconds": -1,
        "stroke": "free", "equipment": [], "intensity": ["sprint"], "intensity_scope": "set",
        "stated": ["rep_distance_m", "rep_seconds", "intensity"],
    }
    sprints.update(sprint_fields)
    easy = {
        "label": "easy swimming for the rest", "intent": "recovery",
        "rounds": 1, "reps": 1, "count_word": "none",
        "rep_distance_m": 0, "rep_seconds": 0, "rep_seconds_each": [],
        "send_off_seconds": 0, "rest_seconds": -1,
        "stroke": "free", "equipment": [], "intensity": ["easy"], "intensity_scope": "set",
        "stated": ["intensity"],
    }
    return {
        "pool_length_m": 0, "total_minutes": 60, "total_distance_m": 1800, "breaks": True,
        "sets": [sprints, easy], "flags": [],
    }


def _reading(payload: dict, **set_fields) -> dict:
    """One sample's reading: `payload` with its second set's fields replaced."""
    out = copy.deepcopy(payload)
    out["sets"][1].update(set_fields)
    return out


def _kick_payload() -> dict:
    """The 7x100 swapped for a kick set — the shape the classification splits rode on."""
    return _reading(
        {**_payload(), "total_minutes": 20},
        label="6x50 kick with board, 15 sek pause", intent="work",
        reps=6, rep_distance_m=50, rep_seconds=55,
        send_off_seconds=0, rest_seconds=15,
        stroke="kick", equipment=["board"],
        stated=["rep_distance_m", "rest_seconds", "stroke", "equipment"],
    )


class _FakeResponse:
    def __init__(self, parsed, stop_reason: str | None = None):
        self.parsed_output = parsed
        self.usage = None
        self.model = "claude-haiku-4-5"
        self.stop_reason = stop_reason or ("end_turn" if parsed is not None else "max_tokens")


class _FakeMessages:
    def __init__(self, payloads):
        self._remaining = list(payloads)
        self._last = payloads[-1]
        self.calls: list[dict] = []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        body = self._remaining.pop(0) if self._remaining else self._last
        if body is _RAISES:
            raise RuntimeError("api blew up")
        if body is _EMPTY:
            return _FakeResponse(None, stop_reason="end_turn")
        parsed = None if body is None else ParsedSwimReport.model_validate(body)
        return _FakeResponse(parsed)


class _FakeClient:
    """Stands in for AsyncAnthropic. `None` = a reply cut off at max_tokens before
    the object closed; `_EMPTY` = a reply that ended normally with no object in it;
    `_RAISES` = a transport failure. All three are lost votes, not crashes."""

    def __init__(self, *payloads):
        self.messages = _FakeMessages(payloads)


_RAISES = object()
_EMPTY = object()


@pytest.mark.anyio
async def test_unanimous_samples_score_full_agreement():
    body = _payload()
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(body, body, body),
    )
    assert report.parser.agreement == 1.0
    assert report.parser.samples == 3
    assert len(report.sets) == 2
    assert report.sets[1].rep_seconds == 81.0


@pytest.mark.anyio
async def test_disagreement_is_scored_and_the_modal_reading_wins():
    """Two samples read 1:21, one read it as 1:31 — the majority carries, and the
    agreement score records that this parse was not unanimous."""
    agree, outlier = _payload(81.0), _payload(91.0)
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(agree, outlier, agree),
    )
    assert report.sets[1].rep_seconds == 81.0
    assert report.parser.agreement == pytest.approx(2 / 3, abs=0.01)


@pytest.mark.anyio
async def test_disagreement_localises_to_the_contested_set_and_blocks_auto_accept():
    """An agreement RATIO is not actionable. A parse the samples split on must
    carry a flag naming the contested set and the competing readings — otherwise
    the gate finds nothing to object to and a known-contested reading is
    auto-accepted as clean."""
    from traen.analytics.swim_report_gate import run_gate

    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(_payload(81.0), _payload(91.0), _payload(81.0)),
    )
    disagreements = [f for f in report.flags if f.code == "SAMPLES_DISAGREED"]
    assert len(disagreements) == 1
    flagged = disagreements[0]
    assert flagged.set_order == 2          # the 7x100, not the untouched warm-up
    assert flagged.options and len(flagged.options) == 2
    assert any("1:21" in o for o in flagged.options)
    assert any("1:31" in o for o in flagged.options)

    result = run_gate(report)
    assert not result.clean
    assert "SAMPLES_DISAGREED" in {f.code for f in result.asks}


@pytest.mark.anyio
async def test_the_options_are_readings_the_athlete_can_pick():
    """The agreement form carries no intent code, but an option goes back
    through `apply_choice`, which reads the canonical grammar — so each option
    must still parse, describe as words rather than falling back to notation,
    and apply the number it names."""
    from traen.analytics.swim_report_gate import apply_choice, describe_canonical

    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(_payload(81.0), _payload(91.0), _payload(81.0)),
    )
    flagged = next(f for f in report.flags if f.code == "SAMPLES_DISAGREED")
    for option, seconds in zip(flagged.options, (81.0, 91.0)):
        assert describe_canonical(option, 2) != option
        assert apply_choice(report, 2, option).sets[1].rep_seconds == seconds


@pytest.mark.anyio
async def test_classification_trivia_never_becomes_a_question():
    """Three reads of one kick set that disagree only on how to CLASSIFY it —
    work or technique, whether "board" was the athlete's word, whether "easy"
    was — are one reading of what the athlete wrote. Before, each such split was
    an ask, and together they made most parses drafts."""
    from traen.analytics.swim_report_gate import run_gate

    work = _kick_payload()
    technique = _reading(work, intent="technique")
    remarked = _reading(
        work, intensity=["easy"], intensity_scope="set",
        stated=["rep_distance_m", "rest_seconds", "stroke", "intensity"],
    )
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(work, technique, remarked),
    )
    assert [f for f in report.flags if f.code == "SAMPLES_DISAGREED"] == []
    assert report.parser.agreement == 1.0
    assert run_gate(report).clean


@pytest.mark.anyio
async def test_the_majority_classification_is_returned_whoever_ran_first():
    """Classification is decided by vote, not by asking — so it must actually
    be the vote. The first sample runs alone and arrives first; were it simply
    returned, a lone dissent on intent would win a third of the time."""
    work = _kick_payload()
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(_reading(work, intent="technique"), work, work),
    )
    assert report.sets[1].intent == "work"


@pytest.mark.anyio
async def test_a_stated_send_off_one_sample_dropped_still_asks():
    """The construct Spark misses most: a send-off stated once for a block and
    not carried onto a set. The number is the athlete's, so the split stays a
    question."""
    from traen.analytics.swim_report_gate import run_gate

    dropped = _reading(_payload(), send_off_seconds=0, stated=["rep_distance_m", "rep_seconds"])
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(_payload(), dropped, _payload()),
    )
    flagged = [f for f in report.flags if f.code == "SAMPLES_DISAGREED"]
    assert [f.set_order for f in flagged] == [2]
    assert any("st2:00" in o for o in flagged[0].options)
    assert any("st" not in o.split(" ", 1)[1] for o in flagged[0].options)
    assert "SAMPLES_DISAGREED" in {f.code for f in run_gate(report).asks}


@pytest.mark.anyio
async def test_a_three_way_split_returns_the_first_sample():
    """No reading has a majority, so the tie-break decides — and it must be the
    same one on every run. It was the iteration order of a set of strings,
    which Python salts per process."""
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(_payload(101.0), _payload(91.0), _payload(81.0)),
    )
    assert report.sets[1].rep_seconds == 101.0
    assert report.parser.agreement == pytest.approx(1 / 3, abs=0.01)


@pytest.mark.anyio
async def test_unanimous_samples_raise_no_disagreement_flag():
    body = _payload()
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=3, client=_FakeClient(body, body, body),
    )
    assert [f for f in report.flags if f.code == "SAMPLES_DISAGREED"] == []


@pytest.mark.anyio
async def test_bounds_are_enforced_not_merely_described():
    """The SDK moves Field bounds into the schema's descriptions, so the model is
    TOLD the range; `messages.parse` validating the reply is what ENFORCES it."""
    payload = _payload()
    payload["sets"][1]["reps"] = 9_999  # outside ParsedSwimSet's le=100
    with pytest.raises(SwimParseError):
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=1, client=_FakeClient(payload),
        )


#: Stands in for the athlete's words, as the model echoes them into a set's label.
ATHLETE_WORDS = "my sore left knee, 7x100 st. 2:00"


@pytest.mark.anyio
async def test_a_reply_the_schema_refuses_logs_and_raises_no_athlete_text():
    """A pydantic error quotes the input it refused: here the set, whose label is the model's echo
    of the athlete's text. The log lines and the error the job stores say how many errors there
    were, never what was refused."""
    payload = _payload()
    payload["sets"][1].update(label=ATHLETE_WORDS, rep_seconds_each=[0])  # breaks the set's own validator
    with capture_logs() as logs, pytest.raises(SwimParseError) as caught:
        await parse_swim_report(TEXT, subject="t@example.com", samples=2, client=_FakeClient(payload))
    unusable = [e for e in logs if e["event"] == "swim parse sample unusable"]
    assert len(unusable) == 2 and {e["error_type"] for e in unusable} == {"ValidationError"}
    assert "knee" not in json.dumps(logs, default=str)
    assert "knee" not in str(caught.value) and "1 error(s)" in str(caught.value)


@pytest.mark.anyio
async def test_a_refusal_logs_and_raises_none_of_the_models_prose(monkeypatch):
    """A refusal's text is the model's prose, which may restate the athlete's report."""
    from traen.llm import swim_parse
    from traen.llm.drivers import StructuredResult

    async def _refuses(**_):
        return StructuredResult(model="m", stop_reason="refusal", refusal=f"I can't help with {ATHLETE_WORDS}")

    monkeypatch.setattr(swim_parse, "tracked_message", _refuses)
    with capture_logs() as logs, pytest.raises(SwimParseError) as caught:
        await parse_swim_report(TEXT, subject="t@example.com", samples=1)
    assert any(e["event"] == "swim parse sample unusable" for e in logs)
    assert "knee" not in json.dumps(logs, default=str)
    assert str(caught.value) == "model refused the parse (stop=refusal)"


@pytest.mark.anyio
async def test_all_samples_failing_escalates_rather_than_losing_the_log():
    good = _payload()
    report = await parse_swim_report(
        TEXT, subject="t@example.com", css_seconds_per_100m=80.0,
        samples=2, client=_FakeClient(_RAISES, _RAISES, good),
    )
    assert report.parser.escalated is True
    assert report.parser.repaired is True
    assert len(report.sets) == 2


@pytest.mark.anyio
async def test_unrecoverable_output_raises():
    with pytest.raises(SwimParseError):
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=1, client=_FakeClient(None, None),
        )


@pytest.mark.anyio
async def test_a_reply_cut_off_at_the_ceiling_says_so():
    """Every sample and the escalation stopped at the output ceiling before the
    object closed. That is the budget failing, not the athlete's wording, and the
    error must be able to say so — the job turns it into a retry, never "reword"."""
    with pytest.raises(SwimParseTruncatedError) as caught:
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=2, client=_FakeClient(None, None, None),
        )
    assert "max_tokens" in str(caught.value)


@pytest.mark.anyio
async def test_replies_cut_off_then_a_dead_escalation_is_still_a_cut_off():
    """The samples reached the model and ran out of room; the escalation then died
    in transport. Nothing here is the athlete's wording either."""
    with pytest.raises(SwimParseTruncatedError):
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=2, client=_FakeClient(None, None, _RAISES),
        )


@pytest.mark.anyio
async def test_an_empty_reply_that_was_not_cut_off_stays_unreadable():
    with pytest.raises(SwimParseError) as caught:
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=1, client=_FakeClient(_EMPTY, _EMPTY),
        )
    assert not isinstance(caught.value, SwimParseTruncatedError)


@pytest.mark.anyio
async def test_samples_cut_off_at_the_ceiling_still_escalate_to_a_report():
    report = await parse_swim_report(
        TEXT, subject="t@example.com", samples=2, client=_FakeClient(None, None, _payload()),
    )
    assert report.parser.escalated is True
    assert len(report.sets) == 2


def test_the_output_ceiling_leaves_room_to_reason_and_is_one_the_transport_can_send():
    """Reasoning is paid out of the output ceiling. At 8 000 tokens Muse Spark spent
    the whole budget reasoning and returned nothing (both production parses on
    2026-09-14), so the ceiling sits well above the object's ~2k tokens. And it is one
    the non-streaming Anthropic call can carry: past that the SDK refuses every call."""
    from traen.config import TraenSettings
    from traen.llm.models import ANTHROPIC_NONSTREAMING_MAX_TOKENS

    assert 16_000 <= TraenSettings.model_fields["swim_parse_max_tokens"].default <= ANTHROPIC_NONSTREAMING_MAX_TOKENS


@pytest.mark.anyio
async def test_set_order_is_restamped_not_trusted():
    """A duplicated order is a model slip the athlete cannot act on, so position
    wins over whatever the model numbered its sets."""
    payload = _payload()
    report = await parse_swim_report(
        TEXT, subject="t@example.com", samples=1, client=_FakeClient(payload),
    )
    assert [s.order for s in report.sets] == [1, 2]


def test_prompt_carries_css_and_athlete_constants_only():
    """Per-athlete numbers go in the prompt; nothing global does — a baked-in
    pace table would impose one athlete's habits on everyone."""
    prompt = build_user_prompt(
        TEXT, css_seconds_per_100m=80.0, constants="easy pace 2:00/100; 25s usually on 0:30"
    )
    assert "1:20 per 100 m" in prompt
    assert "easy pace 2:00/100" in prompt
    assert TEXT.strip() in prompt


def test_prompt_without_css_says_so():
    prompt = build_user_prompt(TEXT, css_seconds_per_100m=None, constants=None)
    assert "unknown" in prompt


@pytest.mark.anyio
async def test_grammar_sentinels_are_normalised_to_domain_nones():
    """The constrained schema avoids nullable unions, but sentinels must never
    leak into the persisted report contract."""
    payload = _payload()
    payload["pool_length_m"] = 0
    payload["total_minutes"] = 0
    payload["sets"][0].update({
        "rep_seconds": 0,
        "rep_seconds_each": [],
        "send_off_seconds": 0,
        "rest_seconds": -1,
        "intensity_scope": "none",
    })
    payload["flags"] = [{
        "code": "UNKNOWN_TERM",
        "message": "unknown shorthand",
        "set_index": 0,
        "options": [],
    }]

    report = await parse_swim_report(
        TEXT, subject="t@example.com", samples=1, client=_FakeClient(payload),
    )

    assert report.pool_length_m is None
    assert report.total_minutes is None
    assert report.sets[0].rep_seconds is None
    assert report.sets[0].rep_seconds_each is None
    assert report.sets[0].send_off_seconds is None
    assert report.sets[0].rest_seconds is None
    assert report.sets[0].intensity_scope is None
    assert report.sets[0].count_word is None
    assert report.total_distance_m is None
    assert report.breaks is False
    assert report.flags[0].set_order is None
    assert report.flags[0].options is None


@pytest.mark.anyio
async def test_a_vague_description_is_transcribed_and_nothing_is_filled():
    """The parse records what was said and marks what is missing. The numbers the
    athlete never gave are the fill's to supply, after the vote (WP13)."""
    report = await parse_swim_report(
        VAGUE, subject="t@example.com", css_seconds_per_100m=120.0,
        samples=1, client=_FakeClient(_vague_payload()),
    )
    sprints, easy = report.sets
    assert (sprints.reps, sprints.count_word, sprints.rep_seconds) == (1, "many", 18.0)
    assert (easy.rep_distance_m, easy.rep_seconds, easy.count_word) == (None, None, None)
    assert (report.total_distance_m, report.total_minutes, report.breaks) == (1800, 60, True)
    assert report.fill_version is None
    assert all(s.estimated == [] for s in report.sets)


@pytest.mark.anyio
async def test_a_number_the_model_guessed_for_a_word_count_is_dropped_at_the_boundary():
    """A count left to a word is not a number the samples can disagree on: three
    reads of "lots of 25s" that wrote three different rep numbers beside the same
    word are one reading, and none of their numbers survives."""
    report = await parse_swim_report(
        VAGUE, subject="t@example.com", css_seconds_per_100m=120.0, samples=3,
        client=_FakeClient(_vague_payload(), _vague_payload(reps=16), _vague_payload(reps=12)),
    )
    assert [f for f in report.flags if f.code == "SAMPLES_DISAGREED"] == []
    assert report.parser.agreement == 1.0
    assert report.sets[0].reps == 1 and report.sets[0].count_word == "many"


@pytest.mark.anyio
async def test_a_number_written_instead_of_the_word_is_still_a_disagreement():
    """One sample turned the word into a number, which is a different reading of
    the athlete's text: the split stays a question."""
    numbered = _vague_payload(reps=16, count_word="none")
    report = await parse_swim_report(
        VAGUE, subject="t@example.com", css_seconds_per_100m=120.0, samples=3,
        client=_FakeClient(_vague_payload(), numbered, _vague_payload()),
    )
    assert [f.set_order for f in report.flags if f.code == "SAMPLES_DISAGREED"] == [1]


def test_the_prompt_asks_for_a_transcription_of_what_is_missing():
    """The two rules that forbade filling are gone (a stated total read as a
    ceiling, a vague count recorded as a guess); what is missing is recorded."""
    from traen.llm.swim_parse import PROMPT_REVISION, SYSTEM_PROMPT

    assert PROMPT_REVISION == 5
    for field in ("count_word", "total_distance_m", "breaks"):
        assert field in SYSTEM_PROMPT
    assert "CEILING" not in SYSTEM_PROMPT


@pytest.mark.anyio
async def test_the_call_is_bounded_and_toolless():
    """The whole point of the transport change: one schema-constrained request,
    no tools, no agent harness, no second turn."""
    client = _FakeClient(_payload())
    await parse_swim_report(TEXT, subject="t@example.com", samples=1, client=client)
    assert len(client.messages.calls) == 1
    call = client.messages.calls[0]
    assert call["output_format"] is ParsedSwimReport
    assert call["max_tokens"] > 0
    assert "tools" not in call
    assert [m["role"] for m in call["messages"]] == ["user"]


class _TimedClient:
    """Records when each call starts and ends, so the sampling schedule itself
    can be asserted: the first sample alone, the rest together."""

    class _Messages:
        def __init__(self, payload, raises_for: set[int] | None = None, delays: dict[int, float] | None = None):
            self._payload = payload
            self._raises_for = raises_for or set()
            self._delays = delays or {}
            self.calls: list[dict] = []
            self.active = 0
            self.max_active = 0
            self.events: list[tuple[str, int]] = []

        async def parse(self, **kwargs):
            import asyncio

            n = len(self.calls)
            self.calls.append(kwargs)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.events.append(("start", n))
            try:
                await asyncio.sleep(self._delays.get(n, 0.02))
            except asyncio.CancelledError:
                self.events.append(("cancelled", n))
                raise
            finally:
                self.active -= 1
            self.events.append(("end", n))
            if n in self._raises_for:
                raise ConnectionError("transport down")
            return _FakeResponse(ParsedSwimReport.model_validate(self._payload))

    def __init__(self, payload, raises_for=None, delays=None):
        self.messages = self._Messages(payload, raises_for, delays)


@pytest.mark.anyio
async def test_the_first_sample_runs_alone_and_the_rest_together():
    """Alone first so the provider's prefix cache is written before the others
    ask for it; together after so three highest-effort samples do not cost three
    serial waits."""
    client = _TimedClient(_payload())
    await parse_swim_report(TEXT, subject="t@example.com", samples=3, client=client)
    m = client.messages
    assert len(m.calls) == 3
    assert m.max_active == 2, "the tail of two ran concurrently"
    assert m.events.index(("end", 0)) < m.events.index(("start", 1))
    assert m.events.index(("end", 0)) < m.events.index(("start", 2))


@pytest.mark.anyio
async def test_progress_is_reported_after_every_completed_sample():
    seen: list[tuple[int, int]] = []

    async def _progress(done: int, total: int) -> None:
        seen.append((done, total))

    await parse_swim_report(
        TEXT, subject="t@example.com", samples=3, client=_TimedClient(_payload()), progress=_progress,
    )
    assert seen == [(1, 3), (2, 3), (3, 3)]


@pytest.mark.anyio
async def test_escalation_is_reported_as_one_more_step():
    seen: list[tuple[int, int]] = []

    async def _progress(done: int, total: int) -> None:
        seen.append((done, total))

    report = await parse_swim_report(
        TEXT, subject="t@example.com", samples=2,
        client=_FakeClient(_RAISES, _RAISES, _payload()), progress=_progress,
    )
    assert report.parser.escalated is True
    assert seen == [(1, 2), (2, 2), (3, 3)]


@pytest.mark.anyio
async def test_a_transport_that_never_answers_is_unavailable_not_unreadable():
    """Nothing reached the model, so rewording is no advice — the caller retries
    later. Distinguished from a parse the model did read and could not use."""
    from traen.llm.swim_parse import SwimParseUnavailableError

    with pytest.raises(SwimParseUnavailableError):
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=2, client=_FakeClient(_RAISES, _RAISES, _RAISES),
        )
    # One sample came back unusable (no structured output): the model was
    # reached, so the failure is the ordinary kind even though the escalation
    # then died in transport.
    with pytest.raises(SwimParseError) as caught:
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=2, client=_FakeClient(None, _RAISES, _RAISES),
        )
    assert not isinstance(caught.value, SwimParseUnavailableError)


@pytest.mark.anyio
async def test_a_progress_callback_that_raises_takes_the_siblings_down():
    """The job runner raises from the callback when the athlete cancelled; the
    other in-flight samples must be cancelled with it, not left spending."""
    import asyncio

    # The third sample is slow, so it is still in flight when the second's
    # progress callback says the job is gone.
    client = _TimedClient(_payload(), delays={2: 1.0})

    class _Gone(Exception):
        pass

    async def _progress(done: int, total: int) -> None:
        if done == 2:
            raise _Gone

    with pytest.raises(_Gone):
        await parse_swim_report(
            TEXT, subject="t@example.com", samples=3, client=client, progress=_progress,
        )
    deadline = asyncio.get_running_loop().time() + 5.0  # a cancelled sample's cleanup takes a loop turn or two
    while client.messages.active and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.01)
    assert client.messages.active == 0
    assert ("cancelled", 2) in client.messages.events  # had it run on, it would have ended after its 1 s
    assert ("end", 2) not in client.messages.events
