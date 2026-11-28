"""Refuse irreversible infrastructure commands before an agent's shell runs them.

A Claude Code `PreToolUse` hook for the `Bash` and `PowerShell` tools, wired in
`.claude/settings.json` (milestone m002, SEC-011). It refuses, with exit code 2 and a
one-line reason on stderr, any command line that:

- deletes Scaleway data: `scw` (or `scaleway-cli`, `scw.cmd`, a full path to either)
  with `rdb instance delete`, `rdb database delete`, `rdb backup delete`,
  `rdb snapshot delete`, `block snapshot delete` (the scheduled backups are the
  instance's volume snapshots, `wiki/operations.md`), `object bucket delete`,
  `registry namespace delete`, `secret delete`, `secret secret delete` or
  `secret version delete`;
- destroys Terraform-managed infrastructure: `terraform destroy`, `tofu destroy`,
  `terraform apply -destroy` or `tofu apply -destroy`, including the
  `hashicorp/terraform` image this project runs Terraform in and the project's own
  wrapper, `infra/scaleway/tf.sh`, which hands its arguments to Terraform unchanged.

Everything else is allowed: read verbs (list, get, info), `terraform plan` and `apply`,
creates and updates, and deletes of resources that hold no data (a container, an image).

Why a hook and not an instruction: `.claude/settings.json` runs every session in
`bypassPermissions` mode, so no permission prompt stands between an agent and the
production database. A hook still runs in that mode, and exit code 2 blocks the call.
It is the local layer of four. IAM scope bounds what a key can reach, `prevent_destroy`
stops Terraform itself, and `scripts/infra/plan_guard.py` fails a CI plan that would
delete a stateful resource. Managed backups and the restore drill bound the damage.

**How a command is read.** Lower-cased. Quotes are dropped, so a quoted path or a
command inside `bash -c "..."` reads like any other word. The line is split into simple
commands at `;`, `&&`, `||`, `|`, `&`, newlines, brackets and braces. An executable
counts wherever it appears in a simple command, so `sudo`, `xargs`, `npx`, `docker run
<image>` and PowerShell's `&` need no special case. After it, options are skipped (and
the value of an option that takes one), and the remaining words must spell a refused
subcommand path. Terraform's paths must start at the first subcommand word, as its
grammar requires. Scaleway's may start later, so an unknown option value before them
cannot hide them.

**False positives are accepted on purpose.** Text that spells one of these commands is
refused even when it is not run: a commit message, a grep pattern, a heredoc. The guard
cannot tell a string from a command a shell will execute (`echo ... | bash`), and a
refused message costs one rewording, while a missed `rdb instance delete` costs the
athletes' data. Text that only mentions the words is fine:
`git commit -m "guard refuses destroying the database"` passes.

**Its reach is the obvious command.** A variable holding the verb, a script written to a
file and run, or a word split by quotes or escapes is out of reach, and is the job of
the layers above. So is a saved plan made with `plan -destroy` and applied later, since
its file name says nothing. `prevent_destroy` makes that plan fail for the stateful
resources.

**The hot path costs nothing.** The command must contain one of `TRIGGERS` before it is
parsed at all. Every name in `EXECUTABLES` contains one, and `test_infra_guard.py`
holds that true. `.claude/settings.json` makes the same test in POSIX sh before Python
starts (about 60 ms against about 230 ms with Python on the owner's machine), so most
shell calls never start an interpreter. Keep the two lists the same. POSIX, because a
runtime can ignore the hook's `shell: bash` and start it under dash, which refused every
Bash call while the command was written in bash (#494).

**Failure policy.** A shell call whose command cannot be read is refused. Only payloads
that name an infrastructure CLI get this far, so the refusal is narrow and loud. A
timeout or a missing interpreter allows, because Claude Code treats a hook that times
out as non-blocking and the settings command exits 0 without Python. The other layers
still stand.

It guards every session. It needs no network, imports only the standard library and
decides in microseconds.

Tests: `tests/traen/scripts/test_infra_guard.py`.
"""

from __future__ import annotations

import json
import re
import sys
from typing import NamedTuple

#: The tools whose `command` this guard reads; the settings matcher sends no other.
SHELL_TOOLS = frozenset({"Bash", "PowerShell"})

#: A command that contains none of these (case-insensitively) names no CLI the guard
#: knows, so it is allowed unparsed. `.claude/settings.json` runs the same test first.
#: `tf.sh` is the wrapper's own name, so `./tf.sh destroy` run inside `infra/scaleway`
#: is parsed although it names no CLI.
TRIGGERS = ("scw", "scaleway", "terraform", "tofu", "tf.sh")

#: An executable's name, with any path, Windows launcher suffix and container image tag
#: removed, mapped to the CLI family whose grammar applies.
EXECUTABLES = {
    "scw": "scw",
    "scaleway-cli": "scw",
    "terraform": "terraform",
    "tofu": "terraform",
    "opentofu": "terraform",
    # infra/scaleway/tf.sh: `exec terraform -chdir=... "$@"`, so Terraform's grammar.
    "tf.sh": "terraform",
}

#: Options that take their value as the NEXT word (`scw -p traen ...`), per family, so
#: the value is not read as a subcommand. Terraform's global option is written
#: `-chdir=DIR`, and its first non-option word is the subcommand, so it has none.
VALUE_OPTIONS = {
    "scw": frozenset({"-c", "--config", "-o", "--output", "-p", "--profile"}),
    "terraform": frozenset(),
}


class Rule(NamedTuple):
    """One refused subcommand path of one CLI family."""

    family: str
    path: tuple[str, ...]
    #: The path must be the first subcommand words, as `terraform destroy` must be.
    first: bool = False
    #: The command must also carry Terraform's `-destroy` option (`terraform apply -destroy`).
    destroy_option: bool = False


RULES: tuple[Rule, ...] = (
    # Scaleway: `scw <namespace> <resource> <verb>`, the deletes of what holds data.
    Rule("scw", ("rdb", "instance", "delete")),
    Rule("scw", ("rdb", "database", "delete")),
    Rule("scw", ("rdb", "backup", "delete")),
    Rule("scw", ("rdb", "snapshot", "delete")),
    Rule("scw", ("block", "snapshot", "delete")),
    Rule("scw", ("object", "bucket", "delete")),
    Rule("scw", ("registry", "namespace", "delete")),
    Rule("scw", ("secret", "delete")),
    Rule("scw", ("secret", "secret", "delete")),
    Rule("scw", ("secret", "version", "delete")),
    # Terraform and OpenTofu.
    Rule("terraform", ("destroy",), first=True),
    Rule("terraform", ("apply",), first=True, destroy_option=True),
)

_RULES_BY_FAMILY: dict[str, tuple[Rule, ...]] = {
    family: tuple(rule for rule in RULES if rule.family == family) for family in VALUE_OPTIONS
}

#: How many words after an executable are read. Real commands need a handful (with
#: Terraform's `-destroy` after a run of `-var k=v` options the most).
WINDOW = 128

_TRIGGER = re.compile("|".join(map(re.escape, TRIGGERS)))
# bash's `\` and PowerShell's backtick line continuations join their lines.
_CONTINUATION = re.compile(r"[\\`]\r?\n")
# Quotes delimit words for a shell; for reading a command they are noise.
_QUOTE = re.compile(r"[\"']")
# Where one simple command ends and the next begins (the backtick is bash's command
# substitution; PowerShell's escape use of it was handled with the continuations).
_SEPARATOR = re.compile(r"&&|\|\||[;&|\r\n(){}`]")
# Word breaks. Commas and square brackets too, so an inline `["terraform", "destroy"]`
# reads as the command it is.
_BREAK = re.compile(r"[\s,\[\]]+")
_PATH = re.compile(r"[\\/]")
_TAG = re.compile(r"[:@]")
_LAUNCHER = re.compile(r"\.(?:exe|cmd|bat|ps1)$")
_DESTROY_OPTION = re.compile(r"--?destroy(?:=(?:true|t|1))?")


def _executable(word: str) -> tuple[str | None, str]:
    """`(family, name)` for an executable word, `(None, name)` for any other word.

    `C:\\...\\scaleway-cli.exe`, `./scw.cmd` and `hashicorp/terraform:1.10` resolve to
    `scaleway-cli`, `scw` and `terraform`.
    """
    name = _LAUNCHER.sub("", _TAG.split(_PATH.split(word)[-1], maxsplit=1)[0])
    return EXECUTABLES.get(name), name


def _refused_path(family: str, rest: list[str]) -> str | None:
    """The refused subcommand path the words after a `family` executable spell, if any."""
    takes_value = VALUE_OPTIONS[family]
    positional: list[str] = []
    options: list[str] = []
    skip_value = False
    for word in rest:
        if skip_value:
            skip_value = False
            continue
        if word.startswith("-"):
            options.append(word)
            skip_value = word in takes_value
            continue
        positional.append(word)
    present = set(positional)
    for rule in _RULES_BY_FAMILY[family]:
        if not present.issuperset(rule.path):
            continue
        size = len(rule.path)
        if rule.first:
            if tuple(positional[:size]) != rule.path:
                continue
        elif not any(tuple(positional[at:at + size]) == rule.path for at in range(len(positional) - size + 1)):
            continue
        if rule.destroy_option and not any(_DESTROY_OPTION.fullmatch(option) for option in options):
            continue
        return " ".join(rule.path) + (" -destroy" if rule.destroy_option else "")
    return None


def refusal(command: str) -> str | None:
    """Why `command` is refused, or None to allow it. Pure, so the tests drive it."""
    lowered = command.lower()
    if not _TRIGGER.search(lowered):
        return None
    text = _QUOTE.sub("", _CONTINUATION.sub("", lowered))
    for segment in _SEPARATOR.split(text):
        if not _TRIGGER.search(segment):
            continue
        words = [word for word in _BREAK.split(segment) if word]
        found: list[tuple[int, str, str]] = []
        for at, word in enumerate(words):
            if _TRIGGER.search(word):
                family, name = _executable(word)
                if family is not None:
                    found.append((at, family, name))
        # An executable governs the words up to the next executable of its own family,
        # so a line of many executables is read once rather than once per executable.
        ends = [len(words)] * len(found)
        next_at: dict[str, int] = {}
        for index in range(len(found) - 1, -1, -1):
            at, family, _ = found[index]
            ends[index] = next_at.get(family, len(words))
            next_at[family] = at
        for (at, family, name), end in zip(found, ends):
            path = _refused_path(family, words[at + 1:min(end, at + 1 + WINDOW)])
            if path:
                return (
                    f'refused "{name} {path}": irreversible infrastructure deletes are the owner\'s '
                    "to run by hand (scripts/infra_guard.py). If this is only text, such as a commit "
                    "message or a search pattern, reword it or read it from a file."
                )
    return None


def decide(tool_name: str, tool_input: object) -> str | None:
    """Return a refusal reason for one tool call, or None to allow it."""
    if tool_name not in SHELL_TOOLS:
        return None
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return f"refused: cannot read the command of this {tool_name} call (scripts/infra_guard.py)"
    return refusal(command)


def main() -> int:
    """The hook: the tool call's JSON on stdin; exit 2 with a reason to refuse, 0 to allow."""
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
        if not isinstance(payload, dict):
            raise ValueError("not a JSON object")
        reason = decide(str(payload.get("tool_name", "")), payload.get("tool_input"))
    except Exception as exc:  # noqa: BLE001 - any failure to read a call refuses it
        reason = f"refused: unreadable hook payload ({type(exc).__name__}) (scripts/infra_guard.py)"
    if reason is None:
        return 0
    print(f"infra guard: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
