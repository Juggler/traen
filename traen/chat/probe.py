"""``traen chat probe``: one synthetic turn, one compaction, one check of a weekly review, one second opinion's first
request and one subagent's sent to the real API, to show it takes the coach's requests as this release writes them.

No athlete data and no database: the release's own system prompt without a name, the published tool definitions (built
for a placeholder subject; no tool runs) and the PubMed ones, and a two-message conversation that says it is a test.
The check is one request as a real one starts (``traen.chat.check.check_request``), over a made-up review that claims
nothing; the second opinion (``traen.opinion.reader``) and the subagent (``traen.chat.subagent``) likewise. Nothing is
stored and the ledger is not written: the events are collected here and the cost printed, with each request's form,
stop reason and token counts. A refused full-form request is retried in the plain form (as a turn does), and a
compaction refused on a prefix ending on the coach's reply is retried trimmed (as a compaction does), so the printout
says which shapes the API took.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import Callable
from functools import partial
from typing import Any

from traen.chat import check, compaction, pubmed, reading, subagent
from traen.chat.clock import clock_line
from traen.chat.request import FULL, PLAIN, compaction_request, turn_request
from traen.chat.tools import CoachTools
from traen.config import TraenSettings
from traen.db.coach_chat_models import CoachEpoch, CoachMessage
from traen.llm.accounting import tracked_chat
from traen.llm.drivers import ChatCallFailed
from traen.opinion import reader, report

#: Never a user: the tool definitions are built for it, and no call runs.
PROBE_SUBJECT = "probe@traen.invalid"
PROBE_TEXT = ("This is a connection test from traen's developer, not the athlete. Reply with one short sentence "
              "and call no tool.")
PROBE_REVIEW = """\
This is a connection test from traen's developer: the review below is made up and claims nothing.

<review>
Rest well tonight, and enjoy the week.
</review>

Call no tool, and answer with the empty result: nothing checked, no findings."""
PROBE_OPINION = """\
This is a connection test from traen's developer: there is no decision to look at.

Call no tool, and answer with every text and list empty."""
PROBE_BRIEF = """\
This is a connection test from traen's developer: there is nothing to look into.

Call no tool, and answer with one short sentence."""


async def _ignore(_event: dict[str, Any]) -> None:
    return None


def _usage(result) -> str:
    u = result.usage
    if u is None:
        return "no usage"
    return (f"input {u.input_tokens or 0:,}, cache read {u.cache_read_tokens or 0:,}, "
            f"cache write {u.cache_write_tokens or 0:,}, output {u.output_tokens or 0:,}")


async def run(settings: TraenSettings, *, client: Any = None) -> list[str]:
    collected: list = []

    def ledger(*, subject: str, events: list) -> None:  # noqa: ARG001 (the ledger writer's signature)
        collected.extend(events)

    tools = CoachTools(athlete_id=uuid.uuid4(), subject=PROBE_SUBJECT, thread_id=uuid.uuid4(),
                       pubmed_url=settings.coach_pubmed_url)
    definitions = await tools.definitions()
    config = compaction.release_config(model=settings.coach_model, effort=settings.coach_effort, name=None,
                                       zone="UTC", tools=definitions)
    epoch = CoachEpoch(model=config.model, effort=config.effort, system_prompt=config.system, tools=config.tools,
                       release=config.release, summary=None, first_seq=1)
    now = dt.datetime.now(dt.timezone.utc)
    rows = [
        CoachMessage(seq=1, role="user", kind="athlete", content=[{"type": "text", "text": PROBE_TEXT}]),
        CoachMessage(seq=2, role="system", kind="clock",
                     content=clock_line(None, now=now, zone=dt.timezone.utc, zone_name="UTC", previous=None)),
    ]
    listed = [d for d in definitions if d["name"].startswith(pubmed.PREFIX)]
    lines = [f"release {config.release[:12]}: {config.model} at {config.effort}; system prompt "
             f"{len(config.system):,} chars; {len(definitions)} tools ({len(listed)} PubMed)"]

    form, reply = FULL, None
    for form in (FULL, PLAIN):
        request, betas = turn_request(epoch, rows, max_tokens=2_000, form=form)
        try:
            reply = await tracked_chat(consumer="coach:probe", subject=PROBE_SUBJECT, model_ref=config.model,
                                       effort=config.effort, request=request, betas=betas, on_event=_ignore,
                                       stop=asyncio.Event(), client=client, ledger_writer=ledger)
        except ChatCallFailed as exc:
            lines.append(f"turn, {form} form: failed ({exc.code}, HTTP {exc.status})")
            if exc.code != "refused_request":
                break
            continue
        lines.append(f"turn, {form} form: {reply.stop_reason}; {_usage(reply)}; "
                     f"blocks {', '.join(b.get('type', '?') for b in reply.content)}")
        break
    if reply is not None and reply.content:
        rows.append(CoachMessage(seq=3, role="assistant", kind="reply", content=reply.content))
        for prefix in (rows, compaction.trimmed(rows)):
            request, betas = compaction_request(epoch, prefix, form=form)
            ending = "the coach's reply" if prefix[-1].role == "assistant" else "the athlete's message"
            try:
                result = await tracked_chat(consumer="coach:probe", subject=PROBE_SUBJECT, model_ref=config.model,
                                            effort=config.effort, request=request, betas=betas, on_event=_ignore,
                                            stop=asyncio.Event(), client=client, ledger_writer=ledger)
            except ChatCallFailed as exc:
                lines.append(f"compaction ending on {ending}: failed ({exc.code}, HTTP {exc.status})")
                if exc.code != "refused_request":
                    break
                continue
            block = compaction.compaction_block(result.content)
            summary = compaction.summary_text(block)
            lines.append(f"compaction ending on {ending}: {result.stop_reason}; "
                         f"{'a compaction block' if block else 'no compaction block'}"
                         f"{f' ({len(summary):,} chars)' if summary else ''}; {_usage(result)}")
            break
    async def one(name: str, request: dict[str, Any], read: Callable[[Any], Any], *,
                  said: tuple[str, str] = ("the JSON validated", "no valid JSON")) -> str:
        """A reader's request, sent once: how it ended, and whether its answer was one that reader could use (what
        ``said`` words, yes and no)."""
        try:
            result = await tracked_chat(consumer="coach:probe", subject=PROBE_SUBJECT, model_ref=config.model,
                                        effort=config.effort, request=request, on_event=_ignore, stop=asyncio.Event(),
                                        client=client, ledger_writer=ledger)
        except ChatCallFailed as exc:
            return f"{name}: failed ({exc.code}, HTTP {exc.status})"
        usable = said[isinstance(read(result), str)]
        return f"{name}: {result.stop_reason}; {usable}; {_usage(result)}"

    lines.append(await one("review check", check.check_request(
        check.read_tools(PROBE_SUBJECT), [{"role": "user", "content": [{"type": "text", "text": PROBE_REVIEW}]}],
        effort=config.effort, max_tokens=2_000), check.read_report))
    lines.append(await one("second opinion", reading.request(
        reader.shape(), reader.tools(PROBE_SUBJECT, set()),
        [{"role": "user", "content": [{"type": "text", "text": PROBE_OPINION}]}],
        effort=config.effort, max_tokens=2_000), partial(reading.read_answer, model=report.Answer)))
    lines.append(await one("subagent", reading.request(
        subagent.shape(), subagent.tools(PROBE_SUBJECT, listed=listed, pubmed_url=settings.coach_pubmed_url),
        [{"role": "user", "content": [{"type": "text", "text": PROBE_BRIEF}]}],
        effort=config.effort, max_tokens=2_000), reading.read_words, said=("a report", "no report")))
    cost = sum(e.cost_usd or 0 for e in collected)
    lines.append(f"cost: {cost:.4f} USD over {len(collected)} priced requests (not written to the ledger)")
    return lines
