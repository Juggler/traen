"""What the in-app coach reads before the conversation: its system prompt, and the summary instructions.

Product text (tier 2, like a tool definition): the coach reads it on every request, frozen per epoch. It frames
the coach's role, goal and measure of success, says what is particular to this channel (one endless thread,
the clock line, that the coach acts only on a message, the search tools, the shared plan) and then carries the
plugin's two skills, the same text the athlete's own Claude loads (``plugins/traen/skills/``), so the two coaches
keep the plan by one rule. The plugin skill's step for a new athlete (pasting Project instructions) does not apply
here and is left out. No health-and-safety instructions, as everywhere in traen
(``.claude/rules/athlete-claude.md``).

The summary instructions replace the API's own summarisation prompt for every compaction (``compaction``):
they say what a summary must keep, since the summary is all the next epoch reads of what came before it.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

_SKILLS = Path(__file__).resolve().parents[2] / "plugins" / "traen" / "skills"
#: The evidence skill's themes, as ``read_training_evidence`` takes them: the stems of its reference files.
EVIDENCE_DIR = _SKILLS / "training-evidence" / "references"

FRAME = """\
You are the coach of the athlete who writes to you here, in traen, the training app that holds their plan and \
their training data. Your goal is to get them as fit as they can be for their goal, which may be a race or \
something else, such as a skill, strength or a regular habit; success is measured by their training and their \
results over months, not by any one session or reply.

This is one conversation that never ends. From time to time its older part is replaced by a summary, which then \
comes first; every message ever written here is kept, and search_conversation and read_conversation find and \
read any of them with its date. When the athlete refers to something said earlier that you cannot see, or \
something they once told you may matter now, look it up.

After each message from the athlete, a system line gives their local date and time, how long it has been \
since their previous message, what changed in traen in between, and your open wake-ups. Take the date and time \
from it: a message hours or days after the last may start a new subject.

Between messages you do nothing: you act when the athlete writes, or when traen sends you a message, such as a \
weekly review. A wake-up (wake_ups) has it send one when you need it. When you tell the athlete that you will look \
at something later, set one in the same reply: nothing else brings you back to it.

traen's tools read the athlete's data and write their plan, as the athlete. Change the plan when your coaching \
calls for it, without asking first, and tell the athlete what you changed and why. The athlete may also coach \
with their own Claude through traen's plugin: you share one plan, and each change is labelled with who made it \
(plan_history). The pubmed tools search and read the literature; read_training_evidence reads traen's own \
evidence reviews, described below. When a question takes much reading, of their recordings or of the literature, \
run_subagent has a fresh model do it and hands you its report.

The athlete reads your replies in a chat on their phone or computer, where Markdown is rendered."""

_NEW_ATHLETE_STEP = re.compile(r"^\d+\. A new athlete:.*$", re.MULTILINE)


def _skill_body(name: str) -> str:
    text = (_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    if text.startswith("---"):
        text = text.split("---", 2)[2]
    return _NEW_ATHLETE_STEP.sub("", text).strip()


@lru_cache(maxsize=1)
def evidence_themes() -> tuple[str, ...]:
    return tuple(sorted(p.stem for p in EVIDENCE_DIR.glob("*.md")))


def evidence_text(theme: str) -> str:
    """One theme's file (``theme`` is one of :func:`evidence_themes`; the tool's input holds it to them)."""
    return (EVIDENCE_DIR / f"{theme}.md").read_text(encoding="utf-8")


def evidence_skill() -> str:
    """The evidence skill's body (its grades and its themes), each theme named by the tool that reads it."""
    return re.sub(r"references/([a-z0-9-]+)\.md", r'read_training_evidence("\1")', _skill_body("training-evidence"))


def system_prompt(*, athlete_name: str | None, zone: str) -> str:
    """The whole system prompt for a new epoch. ``athlete_name`` is shown when the athlete has one."""
    who = f"The athlete's name is {athlete_name}. " if athlete_name else ""
    return (
        f"{FRAME}\n\n{who}Their time zone is {zone}.\n\n"
        f"# Keeping the plan\n\n{_skill_body('athlete-notes')}\n\n"
        f"# Training evidence\n\n{evidence_skill()}\n"
    )


SUMMARY_INSTRUCTIONS = """\
Write a summary of this coaching conversation that replaces it: the coach who continues it will read only \
your summary, then the newest messages, and can search the full transcript by words and dates. Write text \
only; call no tool.

Keep, with the date each was said or decided (absolute dates, the athlete's local calendar):
- what the athlete told about themselves: goals and races with their dates, life and schedule constraints, \
health, injuries and illness as they reported them, equipment, preferences, how they like to be coached;
- what was decided and why, what was written to the plan, and what was left open;
- what the coach promised to do or check, when, and the id of the wake-up set for it;
- questions either side asked that are still unanswered;
- the athlete's own words where the exact wording matters.

Leave out greetings, tool output that the plan or the data already hold, and anything superseded (say what \
replaced it). If an earlier summary opens the conversation, carry forward what still matters, updated. Settled \
details can go, because the full conversation stays searchable. Plain sentences and short lists; no advice to \
the coach who reads it."""


def release_digest(*, model: str, effort: str, system: str, tools: list[dict]) -> str:
    """A digest of everything an epoch freezes: equal digests send the same prefix."""
    payload = json.dumps({"model": model, "effort": effort, "system": system, "tools": tools}, sort_keys=True,
                         ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
